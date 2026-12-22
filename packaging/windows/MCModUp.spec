# Shared frozen runtime for the two installed Windows launchers.
from pathlib import Path
import re
import tomllib

from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo,
)

windows = Path(SPECPATH).resolve()
repo = windows.parents[1]
with (repo / 'pyproject.toml').open('rb') as stream:
    version = tomllib.load(stream)['project']['version']
if not re.fullmatch(r'\d+\.\d+\.\d+', version):
    raise ValueError('The Windows installer expects a numeric major.minor.patch version')
number = tuple(map(int, version.split('.'))) + (0,)
metadata = repo / 'build' / 'windows-metadata'
metadata.mkdir(parents=True, exist_ok=True)
version_file = metadata / 'mcmodup-version.txt'
version_file.write_text(version + '\n', encoding='ascii')


def file_version(filename, description):
    return VSVersionInfo(
        ffi=FixedFileInfo(filevers=number, prodvers=number, OS=0x40004, fileType=1),
        kids=[StringFileInfo([StringTable('040904b0', [
            StringStruct('CompanyName', 'MCModUp'),
            StringStruct('FileDescription', description),
            StringStruct('FileVersion', version),
            StringStruct('OriginalFilename', filename),
            StringStruct('ProductName', 'MCModUp'),
            StringStruct('ProductVersion', version),
        ])]), VarFileInfo([VarStruct('Translation', [1033, 1200])])],
    )


app = Analysis(
    [str(windows / 'entry.py')],
    pathex=[str(repo)],
    datas=[(str(repo / 'mcmodup' / 'templates'), 'mcmodup/templates'), (str(version_file), '.')],
)
archive = PYZ(app.pure)
cli = EXE(archive, app.scripts, [], exclude_binaries=True, name='mcmodup', console=True, upx=False,
          icon=str(windows / 'mcmodup.ico'), version=file_version('mcmodup.exe', 'MCModUp command line'))
desktop = EXE(archive, app.scripts, [], exclude_binaries=True, name='MCModUp-Desktop', console=False, upx=False,
              icon=str(windows / 'mcmodup.ico'), version=file_version('MCModUp-Desktop.exe', 'MCModUp desktop launcher'))
package = COLLECT(cli, desktop, app.binaries, app.datas, name='MCModUp', upx=False)
