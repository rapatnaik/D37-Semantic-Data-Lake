"""User-facing CLI; progress goes to stderr and --json preserves stdout for tools."""
import argparse
from dataclasses import fields
from importlib.metadata import PackageNotFoundError, version
import json
from pathlib import Path
import sys

from .configuration import config_path, configure, environment, read_config
from .execution import build_runtime
from .model import Limits
from .progress import Progress


def parser():
    cli = argparse.ArgumentParser(prog='d37_agent', usage='%(prog)s [--path DIR] [options]',
        description='Analyze the current directory and save an evaluated analysis/ project.',
        epilog='Examples: d37_agent | d37_agent --path ./data | d37_agent --model-timeout 300\n'
               'The previous d37-agent command remains available as an alias.',
        formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument('dataset', nargs='?', help='dataset directory (default: current directory)')
    run = cli.add_argument_group('Run options')
    run.add_argument('--path', '--dataset', dest='dataset_path', metavar='DIR', help='select another dataset directory')
    run.add_argument('--model', default='gpt-oss', help='NRP model (default: gpt-oss)')
    run.add_argument('--reasoning-effort', choices=['none', 'low', 'medium', 'high', 'xhigh', 'max'],
                     help='model reasoning level (default: low for gpt-oss)')
    run.add_argument('--fresh', '--no-resume', dest='no_resume', action='store_true', help='start a new run instead of resuming')
    display = cli.add_argument_group('Output options')
    display.add_argument('--quiet', '-q', action='store_true', help='hide progress messages')
    display.add_argument('--verbose', '-v', action='store_true', help='show per-file progress and full errors')
    display.add_argument('--json', action='store_true', help='print the final result as JSON on stdout')
    setup = cli.add_argument_group('One-time setup')
    setup.add_argument('--configure', action='store_true', help='remember --env-file for future runs, then exit')
    setup.add_argument('--env-file', metavar='FILE', help='load NRP settings from this explicit .env file')
    setup.add_argument('--config', metavar='FILE', help='use another user configuration file')
    setup.add_argument('--build-runtime', action='store_true', help='build the pinned Docker runtime, then exit')
    reproduction = cli.add_argument_group('Replay (no model calls)')
    reproduction.add_argument('--replay', metavar='ANALYSIS', help='rerun a saved analysis project')
    reproduction.add_argument('--output', metavar='DIR', help='empty directory for replay outputs')
    limits = cli.add_argument_group('Resource limits')
    help_text = {
        'seconds': 'total run budget in seconds', 'local_workers': 'local measurement workers (maximum 4)',
        'image_sample_size': 'maximum images measured per image group',
        'code_workers': 'custom-code workers (must be 1)', 'model_concurrency': 'maximum concurrent model requests (maximum 2)',
        'model_requests': 'total model requests, including retries and critique',
        'evaluation_seconds': 'seconds reserved for evaluation', 'execution_seconds': 'timeout for one Docker job',
        'model_timeout': 'timeout in seconds for one model request',
        'model_retries': 'retries for transient model connection failures (0–2)',
    }
    for item in fields(Limits):
        flags = ['--' + item.name.replace('_', '-')]
        if item.name == 'seconds':
            flags.append('--timeout')
        elif item.name == 'local_workers':
            flags.append('--workers')
        limits.add_argument(*flags, dest=item.name, type=int, default=item.default,
                            help=f'{help_text[item.name]} (default: {item.default})')
    try:
        installed = version('d37-semantic-data-lake')
    except PackageNotFoundError:
        installed = 'development'
    cli.add_argument('--version', action='version', version='d37_agent ' + installed)
    return cli


def main(argv=None):
    cli = parser()
    args = cli.parse_args(argv)
    if args.dataset and args.dataset_path:
        cli.error('choose either a positional dataset or --path')
    if args.output and not args.replay:
        cli.error('--output is for --replay; analysis is saved inside the dataset')
    if args.configure and not args.env_file:
        cli.error('--configure requires --env-file /path/to/.env')
    progress = Progress(enabled=not args.quiet, verbose=args.verbose, interval=10 if args.verbose else 30)
    dataset = args.dataset_path or args.dataset or '.'
    try:
        if args.configure:
            destination = config_path(args.config)
            source = configure(destination, args.env_file)
            result = {'config': str(destination), 'env_file': str(source)}
            print(json.dumps(result) if args.json else f'Configured. You can now run d37_agent from a dataset directory.\nConfig: {destination}')
            return 0
        if args.build_runtime:
            with progress.waiting('setup', 'Building the pinned Docker runtime'):
                image = build_runtime()
            print(json.dumps({'image_id': image}) if args.json else f'Docker runtime ready: {image}')
            return 0
        if args.replay:
            from .replay import replay
            result = replay(args.replay, dataset_root=dataset if args.dataset or args.dataset_path else None,
                            output_root=args.output, progress=progress)
            if args.json:
                print(json.dumps(result))
            else:
                print(('Replay matched.' if result['passed'] else 'Replay found differences.')
                      + '\nResults: ' + result['output_root'])
            return 0 if result['passed'] else 1
        settings = read_config(config_path(args.config))
        with environment(env_file=args.env_file or settings.get('env_file'), reasoning_effort=args.reasoning_effort, model=args.model):
            from .pipeline import run
            limits = Limits(**{item.name: getattr(args, item.name) for item in fields(Limits)})
            result = run(dataset, limits=limits, model_name=args.model, resume=not args.no_resume, progress=progress)
        report = str(Path(dataset).resolve() / 'analysis/report.md')
        errors = list(result['errors'])
        if result.get('evaluation_failed'):
            checks_path = Path(report).parent / 'evaluation/checks.json'
            if checks_path.is_file():
                for check in json.loads(checks_path.read_text()).get('checks', []):
                    if not check['passed']:
                        errors.append(f"{check['check']}: {check.get('detail', 'failed')}")
        if args.json:
            print(json.dumps({'status': result['status'], 'run_id': result['run_id'],
                              'errors': errors, 'failed_phase': result.get('failed_phase'), 'report': report}))
        else:
            status = result['status']
            outcome = 'failed' if status == 'unsupported' else status
            print('Run outcomes')
            for key, label in (('complete', 'Fully complete'), ('partial', 'Partially complete'),
                               ('failed', 'Failed or unsupported')):
                selected = key == outcome
                if selected and status in {'failed', 'unsupported'}:
                    label += f' ({status})'
                print(f'{"▶" if selected else " "} {label}{"  ← this run" if selected else ""}')
            detail = f"Stopped during {result['failed_phase']}" if result.get('failed_phase') else ''
            if errors:
                error = '; '.join(errors) if result.get('failed_phase') == 'setup' else errors[0]
                if not args.verbose and ('CERTIFICATE_VERIFY_FAILED' in error or 'CertificateTrustError' in error):
                    error = "NRP's TLS certificate could not be verified. Check network filtering or certificate trust."
                elif not args.verbose:
                    error = error.splitlines()[0][:220]
                detail = f'{detail}: {error}' if detail else error
            if detail:
                print(detail)
            print('Report: ' + report)
            if args.verbose:
                for error in errors[1:]:
                    print('  ' + error)
        return 0 if result['status'] == 'complete' else 2 if result['status'] in {'partial', 'unsupported'} else 1
    except KeyboardInterrupt:
        print('\nStopped. Completed work is saved; run d37_agent again to resume.', file=sys.stderr)
        return 130
    except (ValueError, OSError, RuntimeError, ImportError) as error:
        print(f'd37_agent: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
