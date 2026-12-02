"""Cross-process ownership lock for the live runtime's health lease."""
from pathlib import Path
import errno
import os
import secrets


def _lock(file, acquire):
    file.seek(0)
    if os.name == 'nt':
        import msvcrt
        msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK if acquire else msvcrt.LK_UNLCK, 1)
    else:
        import fcntl
        fcntl.flock(file.fileno(), (fcntl.LOCK_EX | fcntl.LOCK_NB) if acquire else fcntl.LOCK_UN)


def lock_path(database, token=None):
    if str(database)==':memory:': return None
    if token is not None and (not isinstance(token,str) or len(token)!=32 or any(c not in '0123456789abcdef' for c in token)):
        raise ValueError('invalid owner token')
    return Path(str(Path(database).resolve())+'.live-owner'+('-'+token if token else '')+'.lock')


class LiveOwnerLock:
    def __init__(self, database):
        self.path_database=database
        self.path=lock_path(database)
        if self.path is None: raise ValueError('live owner requires a file-backed database')
        self.file=None
        self.token=secrets.token_hex(16)
        self.lease_file=None

    def acquire(self):
        if self.file is not None: raise ValueError('owner already acquired')
        self.path.parent.mkdir(parents=True,exist_ok=True)
        stream=open(self.path,'a+b')
        try:
            if stream.seek(0,2)==0:
                stream.write(b'\0'); stream.flush()
            _lock(stream,True)
            lease=open(lock_path(self.path_database,self.token),'a+b')
            if lease.seek(0,2)==0:
                lease.write(b'\0'); lease.flush()
            try: _lock(lease,True)
            except Exception: lease.close(); raise
        except Exception:
            stream.close()
            raise
        self.file=stream
        self.lease_file=lease

    def close(self):
        if self.lease_file is not None:
            try: _lock(self.lease_file,False)
            finally: self.lease_file.close(); self.lease_file=None
        if self.file is not None:
            try: _lock(self.file,False)
            finally: self.file.close(); self.file=None


def owner_is_running(database, token=None):
    try: path=lock_path(database,token)
    except ValueError: return False
    if path is None or not path.exists(): return False
    try:
        with open(path,'r+b') as stream:
            try: _lock(stream,True)
            except OSError as exc:
                if os.name == 'nt':
                    code=getattr(exc,'winerror',None)
                    return code in (33,36) or (code is None and exc.errno in (errno.EACCES,errno.EAGAIN))
                return exc.errno in (errno.EACCES,errno.EAGAIN)
            _lock(stream,False)
            return False
    except OSError:
        return False
