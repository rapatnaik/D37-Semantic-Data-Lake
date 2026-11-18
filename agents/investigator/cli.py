"""Public batch entry point; nonzero exit codes make partial runs visible."""
import argparse
from dataclasses import fields
import json
import sys

from .execution import build_runtime
from .model import Limits


def main(argv=None):
    parser = argparse.ArgumentParser(prog='d37-agent', description='Analyze a dataset directory into an evaluated analysis/ project.')
    parser.add_argument('dataset', nargs='?', default='.', help='dataset directory (default: current directory)')
    parser.add_argument('--model', default='gpt-oss')
    parser.add_argument('--no-resume', action='store_true')
    parser.add_argument('--build-runtime', action='store_true', help='Build the curated Docker runtime, then exit')
    parser.add_argument('--replay', metavar='ANALYSIS', help='Replay a finalized project without model calls')
    parser.add_argument('--output', help='Empty replay output directory')
    for item in fields(Limits):
        parser.add_argument('--' + item.name.replace('_', '-'), type=int, default=item.default)
    args = parser.parse_args(argv)
    try:
        if args.build_runtime:
            print(build_runtime())
            return 0
        if args.replay:
            from .replay import replay
            result = replay(args.replay, dataset_root=None if args.dataset == '.' else args.dataset, output_root=args.output)
            print(json.dumps(result))
            return 0 if result['passed'] else 1
        from .pipeline import run
        limits = Limits(**{item.name: getattr(args, item.name) for item in fields(Limits)})
        result = run(args.dataset, limits=limits, model_name=args.model, resume=not args.no_resume)
        print(json.dumps({'status': result['status'], 'run_id': result['run_id'], 'errors': result['errors']}))
        return 0 if result['status'] == 'complete' else 2 if result['status'] in {'partial', 'unsupported'} else 1
    except (ValueError, OSError, RuntimeError) as error:
        print(f'd37-agent: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
