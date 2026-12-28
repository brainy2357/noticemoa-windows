"""python.org의 Python 3.14로 dist 폴더에 EXE를 만든다. 필요한 패키지는 requirements-build.txt에 있다."""
from pathlib import Path
import PyInstaller.__main__

ROOT = Path(__file__).resolve().parent

if __name__ == '__main__':
    PyInstaller.__main__.run([str(ROOT / '공지모아.spec'), '--noconfirm',
                              '--distpath', str(ROOT / 'dist'), '--workpath', str(ROOT / 'build')])
    print(*(ROOT / 'dist').glob('*.exe'), sep='\n')
