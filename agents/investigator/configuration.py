"""User configuration stores an env-file reference, never a copy of credentials."""
from contextlib import contextmanager
import os
from pathlib import Path

from .io import read_json, save_json

NRP_VARIABLES = ('NRP_KEY', 'NRP_CACHE_SALT', 'NRP_REASONING_EFFORT', 'D37_NRP_ENDPOINT')


def config_path(explicit=None):
    if explicit or os.environ.get('D37_CONFIG_FILE'):
        return Path(explicit or os.environ['D37_CONFIG_FILE']).expanduser()
    root = Path(os.environ.get('XDG_CONFIG_HOME', Path.home() / '.config'))
    return root / 'd37-agent/config.json'


def read_config(path):
    if not path.exists():
        return {}
    value = read_json(path)
    if not isinstance(value, dict) or set(value) - {'env_file'}:
        raise ValueError(f'Invalid configuration in {path}')
    if 'env_file' in value and (not isinstance(value['env_file'], str) or not value['env_file']):
        raise ValueError('Configured env_file must be a nonempty path')
    return value


def configure(path, env_file):
    source = Path(env_file).expanduser().resolve(strict=True)
    if not source.is_file():
        raise ValueError('--env-file must point to a file')
    if path.resolve() == source:
        raise ValueError('Configuration and env-file paths must be different; the env file was not changed')
    save_json(path, {'env_file': str(source)})
    path.chmod(0o600)
    return source


@contextmanager
def environment(*, env_file=None, reasoning_effort=None, model='gpt-oss'):
    updates = {}
    if env_file:
        from dotenv import dotenv_values
        source = Path(env_file).expanduser().resolve(strict=True)
        # Read only the explicit file, disable interpolation, and ignore unrelated
        # environment keys. Never discover or execute a dataset's .env implicitly.
        values = dotenv_values(source, interpolate=False)
        updates = {k: values[k] for k in NRP_VARIABLES if values.get(k) is not None and k not in os.environ}
    if reasoning_effort is not None:
        updates['NRP_REASONING_EFFORT'] = reasoning_effort
    elif 'NRP_REASONING_EFFORT' not in os.environ and 'NRP_REASONING_EFFORT' not in updates and model == 'gpt-oss':
        updates['NRP_REASONING_EFFORT'] = 'low'
    old = {key: os.environ.get(key) for key in updates}
    os.environ.update(updates)
    try:
        yield
    finally:
        for key, value in old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
