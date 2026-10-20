"""Bounded project input and directory-pinned publication on Linux and Windows."""
from contextlib import ExitStack, contextmanager
import os
from pathlib import Path
import secrets
import stat


class FileError(ValueError):
    pass


def identity(info):
    return info.st_dev, info.st_ino


class Directory:
    def __init__(self,path,descriptor=None,handle=None):
        self.path,self.descriptor,self.handle=Path(path),descriptor,handle
        self.info=self.windows_info() if handle is not None else os.fstat(descriptor)

    def windows_info(self):
        from ivwinfiles import info
        record=info(self.handle)
        if record.st_file_attributes & 0x400 or not stat.S_ISDIR(record.st_mode):
            raise FileError('The project directory changed into a link; try again. The output was not executed.')
        return record

    def current(self):
        info=self.windows_info() if self.handle is not None else os.stat(self.path,follow_symlinks=False)
        if not stat.S_ISDIR(info.st_mode) or identity(info)!=identity(self.info):
            raise FileError('The project directory changed; try again. The output was not executed.')

    @contextmanager
    def child(self,name,create=False):
        if self.handle is not None:
            from ivwinfiles import child,close
            handle=child(self.handle,name,directory=True,create=create)
            try:yield Directory(self.path/name,handle=handle)
            finally:close(handle)
        else:
            if create:
                try:os.mkdir(name,0o755,dir_fd=self.descriptor)
                except FileExistsError:pass
            descriptor=os.open(name,os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC | os.O_NOFOLLOW,dir_fd=self.descriptor)
            try:yield Directory(self.path/name,descriptor)
            finally:os.close(descriptor)

    @contextmanager
    def file(self,name):
        if self.handle is not None:
            import msvcrt
            from ivwinfiles import child,close,info
            handle=child(self.handle,name)
            try:
                if info(handle).st_file_attributes & 0x400:
                    raise FileError('The project input was replaced by a link.')
                descriptor=msvcrt.open_osfhandle(handle,os.O_RDONLY | os.O_BINARY)
            except BaseException:
                close(handle)
                raise
            try:os.set_inheritable(descriptor,False)
            except BaseException:
                os.close(descriptor)
                raise
        else:
            descriptor=os.open(name,os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK,dir_fd=self.descriptor)
        try:
            if not stat.S_ISREG(os.fstat(descriptor).st_mode):
                raise FileError('The project input must be a regular file.')
            yield descriptor
        finally:os.close(descriptor)

    def publish(self,name,binary):
        if self.handle is not None:
            return self.windows_publish(name,binary)
        self.current()
        temporary='.ivc-'+secrets.token_hex(16)
        descriptor=None;owned=None
        def status(filename):
            return os.stat(filename,dir_fd=self.descriptor,follow_symlinks=False)
        def unlink(filename):
            os.unlink(filename,dir_fd=self.descriptor)
        try:
            try:existing=status(name)
            except FileNotFoundError:pass
            else:
                if not stat.S_ISREG(existing.st_mode) or getattr(existing,'st_file_attributes',0) & 0x400:
                    raise FileError('Build output must be an ordinary file, without a link or special-file target.')
            flags=os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os,'O_CLOEXEC',0) | getattr(os,'O_BINARY',0)
            descriptor=os.open(temporary,flags | os.O_NOFOLLOW,0o600,dir_fd=self.descriptor)
            owned=identity(os.fstat(descriptor))
            with os.fdopen(descriptor,'wb') as stream:
                descriptor=None
                stream.write(binary)
                if os.name!='nt':os.fchmod(stream.fileno(),0o755)
                stream.flush();os.fsync(stream.fileno())
                written=os.fstat(stream.fileno())
            if identity(status(temporary))!=identity(written):
                raise FileError('Build output changed before publication; try again.')
            os.replace(temporary,name,src_dir_fd=self.descriptor,dst_dir_fd=self.descriptor)
            owned=None
            os.fsync(self.descriptor)
            self.current()
        finally:
            if descriptor is not None:os.close(descriptor)
            if owned is not None:
                try:
                    if identity(status(temporary))==owned:unlink(temporary)
                except FileNotFoundError:pass


    def windows_publish(self,name,binary):
        import msvcrt
        from ivwinfiles import child,close,info,rename,discard
        self.current()
        try:existing=child(self.handle,name,query=True)
        except FileNotFoundError:pass
        else:
            try:
                if info(existing).st_file_attributes & 0x400:
                    raise FileError('Build output was replaced by a link.')
            finally:close(existing)
        handle=child(self.handle,'.ivc-'+secrets.token_hex(16),create=True,write=True)
        descriptor=None;published=False
        try:
            descriptor=msvcrt.open_osfhandle(handle,os.O_WRONLY | os.O_BINARY)
            os.set_inheritable(descriptor,False)
            with os.fdopen(descriptor,'wb',closefd=False) as stream:
                stream.write(binary);stream.flush();os.fsync(stream.fileno())
            rename(handle,self.handle,name)
            published=True
            self.current()
        finally:
            try:
                if not published:discard(handle)
            finally:
                if descriptor is None:close(handle)
                else:os.close(descriptor)


@contextmanager
def directory(path,expected=None):
    path=Path(path)
    with ExitStack() as stack:
        if os.name=='nt':
            from ivwinfiles import anchor,child,close
            handle=anchor(path.anchor)
            stack.callback(close,handle)
            Directory(Path(path.anchor),handle=handle)
            for name in path.parts[1:]:
                handle=child(handle,name,directory=True)
                stack.callback(close,handle)
                Directory(path,handle=handle)
            result=Directory(path,handle=handle)
        else:
            flags=os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC | os.O_NOFOLLOW
            descriptor=os.open(path.anchor,flags)
            stack.callback(os.close,descriptor)
            for name in path.parts[1:]:
                descriptor=os.open(name,flags,dir_fd=descriptor)
                stack.callback(os.close,descriptor)
            result=Directory(path,descriptor)
        if expected is not None and identity(result.info)!=expected:
            raise FileError('The selected project root was replaced; open the project again.')
        yield result


class ProjectFiles:
    def __init__(self,root,expected=None):
        self.root,self.expected=Path(root),expected

    def __enter__(self):
        self.context=directory(self.root,self.expected)
        self.directory=self.context.__enter__()
        self.identity=identity(self.directory.info)
        return self

    def __exit__(self,*error):
        return self.context.__exit__(*error)

    @contextmanager
    def open(self,relative):
        self.directory.current()
        try:path=(self.root/relative).resolve(strict=True)
        except RuntimeError as error:raise FileError('Project input contains a link loop.') from error
        if not path.is_relative_to(self.root) or path==self.root:
            raise FileError('Project inputs must stay inside the project directory.')
        parts=path.relative_to(self.root).parts
        with ExitStack() as stack:
            parent=self.directory
            for name in parts[:-1]:parent=stack.enter_context(parent.child(name))
            descriptor=stack.enter_context(parent.file(parts[-1]))
            yield path,descriptor
        self.directory.current()

    def read(self,relative,maximum,label,limit):
        with self.open(relative) as (path,descriptor):
            before=os.fstat(descriptor)
            if before.st_size>maximum:raise FileError(f'{label} exceeds the {limit} limit')
            data=bytearray()
            while len(data)<=maximum:
                block=os.read(descriptor,min(65536,maximum+1-len(data)))
                if not block:break
                data.extend(block)
            if len(data)>maximum:raise FileError(f'{label} exceeds the {limit} limit')
            after=os.fstat(descriptor)
            fields=('st_dev','st_ino','st_size','st_mtime_ns','st_ctime_ns')
            if any(getattr(before,name)!=getattr(after,name) for name in fields) or len(data)!=before.st_size:
                raise FileError(f'{label} changed while reading; try again')
            try:text=data.decode('utf-8')
            except UnicodeError as error:raise FileError(f'{label} must use UTF-8') from error
        return path,text

    def publish(self,name,binary):
        with self.directory.child('build',create=True) as target:
            target.publish(name,binary)
        self.directory.current()


def publish_file(path,binary):
    path=Path(path).absolute()
    with directory(path.parent.resolve(strict=True)) as parent:
        parent.publish(path.name,binary)
