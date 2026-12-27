# SPDX-License-Identifier: GPL-3.0-only
"""Three-peer desktop entry point."""
import sys,os
from pathlib import Path
HOME=Path(__file__).resolve().parent
sys.path[:0]=[str(HOME.parent/'workbench'),str(HOME.parent),str(HOME/'ui4')]
import center

if __name__=='__main__':
    center.bootstrap()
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
