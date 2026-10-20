"""Small, declarative Invariant projects. Manifests never contain build hooks."""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path, PurePosixPath
import re
import tomllib

from ivfiles import FileError as ProjectError, ProjectFiles

MANIFEST = 'invariant.toml'
NAME = re.compile(r'[A-Za-z][A-Za-z0-9_-]{0,63}\Z')
EXTENSIONS = {'high': '.iv', 'low': '.ivl'}


@dataclass(frozen=True)
class Project:
    root: Path
    name: str
    language: str
    source: Path
    root_identity: tuple[int, int]
    manifest: Path

    def read_source(self) -> str:
        with ProjectFiles(self.root,self.root_identity) as files:
            _path,text=files.read(self.source.relative_to(self.root),1024*1024,'source','1 MiB')
        return text

    def publish(self,binary: bytes) -> Path:
        with ProjectFiles(self.root,self.root_identity) as files:
            files.publish(self.name,binary)
        return self.root/'build'/self.name

    def output_path(self) -> Path:
        output = self.root / 'build' / self.name
        resolved = output.resolve()
        if (output.parent.resolve() != output.parent or not resolved.is_relative_to(output.parent)
                or resolved in (self.source, self.root / MANIFEST)):
            raise ProjectError('project output must stay inside its build directory and differ from source')
        return output


def load_project(directory: Path) -> Project:
    root = directory.resolve(strict=True)
    manifest = root / MANIFEST
    if not root.is_dir():
        raise ProjectError(f'not a project directory: {root}')
    with ProjectFiles(root) as files:
        manifest,text=files.read(MANIFEST,16384,'manifest','16 KiB')
        root_identity=files.identity
    try:data=tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:raise ProjectError(f'{manifest}: {error}') from None
    if set(data) != {'format', 'project'} or type(data.get('format')) is not int or data['format'] != 1:
        raise ProjectError(f'{manifest}: expected format = 1 and a [project] table')
    config = data['project']
    if not isinstance(config, dict) or set(config) != {'name', 'language', 'entry'}:
        raise ProjectError(f'{manifest}: [project] requires only name, language and entry')
    name, language, entry = config['name'], config['language'], config['entry']
    if not isinstance(name, str) or not NAME.fullmatch(name):
        raise ProjectError('project name must start with a letter and contain 1..64 letters, digits, _ or -')
    if not isinstance(language, str) or language not in EXTENSIONS:
        raise ProjectError('project language must be high or low')
    if not isinstance(entry, str) or not entry or '\\' in entry or ':' in entry:
        raise ProjectError('project entry must be a relative path using / separators')
    relative = PurePosixPath(entry)
    if relative.is_absolute() or '..' in relative.parts:
        raise ProjectError('project entry must stay inside the project directory')
    if relative.suffix != EXTENSIONS[language]:
        raise ProjectError(f'project entry for {language} must end in {EXTENSIONS[language]}')
    with ProjectFiles(root,root_identity) as files:
        with files.open(relative) as (source,_descriptor):pass
    return Project(root,name,language,source,root_identity,manifest)


def find_project(directory: Path) -> Project:
    start = directory.resolve(strict=True)
    for root in (start, *start.parents):
        manifest = root / MANIFEST
        # A broken or invalid nearest manifest is an error, never a reason to
        # silently build a different project from a parent directory.
        if manifest.exists() or manifest.is_symlink():
            return load_project(root)
    raise ProjectError(f'no {MANIFEST} found; use ivc new FOLDER or provide a source file')


def create_project(directory: Path, language: str = 'high', name: str | None = None) -> Project:
    root = directory.absolute()
    if language not in EXTENSIONS:
        raise ProjectError('project language must be high or low')
    if name is None:
        name = re.sub(r'[^A-Za-z0-9_-]+', '-', root.name).strip('-_')[:64]
    if not NAME.fullmatch(name):
        raise ProjectError('choose --name starting with a letter and containing 1..64 letters, digits, _ or -')
    entry = 'main' + EXTENSIONS[language]
    if language == 'high':
        source = 'print("Hello from Invariant");\nlet answer: i64 = 6 * 7;\nprint(answer);\n'
    else:
        source = ('# Native Linux write(fd, address, length), then integer arithmetic.\n'
                  'text greeting "Hello from Invariant Low\\n"\n'
                  'push 1\naddr greeting\npush 25\nsyscall 1 3\ndrop\n'
                  'push 6\npush 7\nmul\nprint\npush 0\nexit\n')
    contents = {
        MANIFEST: 'format = 1\n\n[project]\n' + ''.join(f'{key} = {json.dumps(value)}\n' for key, value in
                  (('name', name), ('language', language), ('entry', entry))),
        entry: source,
        '.gitignore': '/build/\n',
        'README.md': (f'# {name}\n\nEdit `{entry}` in Invariant Editor through Terminal\'s Project menu:\n\n'
                      '```sh\nivc check\nivc build\nivc run\n```\n\n'
                      f'The native executable is `build/{name}`. Commands also work from subfolders.\n'
                      'In Invariant Terminal, use Project > Open project, then Edit source, Check, Build or Run.\n'
                      'Programs target Linux x86-64. Check and build also work on Windows.\n'),
    }
    # Refuse even an empty existing directory. Exclusive file creation also
    # avoids overwriting a file introduced concurrently during scaffolding.
    root.mkdir(parents=True, exist_ok=False)
    for filename, content in contents.items():
        with (root / filename).open('x', encoding='utf-8', newline='\n') as stream:
            stream.write(content)
    return load_project(root)
