# SPDX-License-Identifier: GPL-3.0-only
"""Three-peer desktop entry point."""
import sys,os
from pathlib import Path
HOME=Path(__file__).resolve().parent
sys.path[:0]=[str(HOME.parent/'workbench'),str(HOME.parent),str(HOME/'ui4')]
import center

if __name__=='__main__':
    try:
        center.bootstrap()
    except (OSError,ValueError,center.sqlite3.Error) as exc:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None,'任务库暂不可用，请先保留原目录和备份。\n'+str(exc)[:220],'三端工作台',16)
        sys.exit(1)
    if len(sys.argv)>1 and sys.argv[1] in ('--permissions','--device','--new','--transfer','--cancel'):
        import view
        from panels import standalone
        standalone(*sys.argv[1:4]);sys.exit()
    try:
        from view import main
        main()
    except Exception as e:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None,'无法启动主界面。请检查桌面依赖。\n'+type(e).__name__+' '+str(e)[:200],'任务中心',16)
