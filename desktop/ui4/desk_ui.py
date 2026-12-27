# SPDX-License-Identifier: GPL-3.0-only
"""Qt 5 primitives. Keep SVG files local and trusted. Fluent loads on dialog open."""
from functools import lru_cache
from pathlib import Path
import PyQt5
from PyQt5.QtCore import QBuffer, QIODevice, QCoreApplication

# Qt 5 can convert a non-ASCII Windows prefix to '?' before loading qwindows.dll.
# Pass the installed wheel's Unicode path before creating any QApplication.
_plugins = Path(PyQt5.__file__).resolve().parent / 'Qt5' / 'plugins'
if _plugins.is_dir():
    QCoreApplication.addLibraryPath(str(_plugins))
import app_icons
from PyQt5.QtCore import Qt, QSize, QByteArray
from PyQt5.QtGui import QColor, QFont, QPainter, QIcon, QPixmap
from PyQt5.QtSvg import QSvgRenderer
from PyQt5.QtWidgets import (QLabel, QHBoxLayout, QVBoxLayout, QFrame, QWidget,
                             QPushButton, QSizePolicy, QLineEdit, QApplication, QTabBar)

PAPER='#ffffff'
INK='#191e30'
MUTED='#5e687f'
LINE='#e3e6ef'
ACCENT='#5147d7'
TINT='#efedff'
GREEN='#0c795b'
@lru_cache(maxsize=3)
def app_pixmap(name):
    """Copy the native icon once, independent of widget size or active theme."""
    if name == 'codex':
        data=app_icons.codex_logo()
        picture=QPixmap()
        if data and picture.loadFromData(data,'PNG'):
            return picture
    with app_icons.native_icon(name) as handle:
        if handle:
            try:
                from PyQt5.QtWinExtras import QtWin
                picture=QtWin.fromHICON(handle)
                if not picture.isNull():
                    return picture
            except (ImportError, OSError, RuntimeError, ValueError):
                pass
    return None


@lru_cache(maxsize=3)
def logo_html(actor):
    if actor not in app_icons.DESKTOP_NAMES:return ''
    # Keep file names, local paths and custom URL handlers out of rich text.
    buffer=QBuffer()
    if not buffer.open(QIODevice.WriteOnly):return ''
    if not icon(actor,s=17).pixmap(34,34).save(buffer,'PNG'):return ''
    source=bytes(buffer.data().toBase64()).decode('ascii')
    return '<img width="17" height="17" style="vertical-align:middle" src="data:image/png;base64,'+source+'"> &nbsp;'


def setup(app):
    app.setStyle('Fusion')
    app.setFont(font(14))
    app.setStyleSheet("""
    QAbstractSpinBox:focus,QComboBox:focus{border:1px solid #756be7;} QToolTip{background:#202639;color:white;border:0;padding:6px;}
    QScrollBar:vertical{background:transparent;width:8px;margin:1px;}
    QScrollBar::handle:vertical{background:#c8ccd9;min-height:30px;border-radius:3px;}
    QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0;}
    QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical{background:transparent;}
    """)

def font(px=14,weight=400,mono=False):
    f=QFont('Consolas' if mono else 'Microsoft YaHei UI')
    f.setPixelSize(px)
    f.setWeight(QFont.Bold if weight>=650 else QFont.DemiBold if weight>=550 else QFont.Normal)
    f.setHintingPreference(QFont.PreferNoHinting)
    f.setStyleStrategy(QFont.PreferAntialias | QFont.NoSubpixelAntialias)
    return f

@lru_cache(240)
def icon(name,color=MUTED,s=18):
    if name in ('codex','hermes','dsh'):
        art=app_pixmap(name)
        if art is not None:
            px=art.scaled(s*2,s*2,Qt.KeepAspectRatio,Qt.SmoothTransformation)
            px.setDevicePixelRatio(2)
            ic=QIcon()
            for mode in (QIcon.Normal,QIcon.Active,QIcon.Selected):
                ic.addPixmap(px,mode,QIcon.Off);ic.addPixmap(px,mode,QIcon.On)
            return ic
        name={'codex':'terminal','hermes':'feather','dsh':'waves'}[name]
        color={'terminal':'#1d344f','feather':'#8a4e20','waves':'#365ee8'}[name]
    from glyphs import VECTORS
    source=VECTORS.get(name,VECTORS['bot']).replace('currentColor',color).replace('stroke-width="2"','stroke-width="1.85"')
    svg=QSvgRenderer(QByteArray(source.encode()))
    if not svg.isValid():raise ValueError(name)
    pix=QPixmap(s*2,s*2);pix.fill(Qt.transparent)
    p=QPainter(pix);p.setRenderHint(QPainter.Antialiasing);svg.render(p);p.end()
    pix.setDevicePixelRatio(2)
    ic=QIcon(pix)
    for m in (QIcon.Active,QIcon.Selected):ic.addPixmap(pix,m)
    return ic

def box(direction='h',margin=0,gap=0,bg=None,r=0,stroke=None):
    w=QFrame();w.setFrameShape(QFrame.NoFrame)
    lay=(QHBoxLayout if direction=='h' else QVBoxLayout)(w)
    lay.setContentsMargins(*((margin,)*4 if isinstance(margin,int) else margin));lay.setSpacing(gap)
    if bg or stroke:
        w.setObjectName('panel')
        w.setStyleSheet('QFrame#panel{background:%s;border:%s;border-radius:%spx;}'%(bg or 'transparent','1px solid '+stroke if stroke else '0',r))
    return w
def add(w,*children):
    for el in children:
        if el is None:w.layout().addStretch(1)
        elif isinstance(el,int):w.layout().addSpacing(el)
        elif isinstance(el,tuple):w.layout().addWidget(*el)
        else:w.layout().addWidget(el)
    return w

def txt(value='',size=14,weight=400,color=INK,wrap=False,mono=False):
    w=QLabel();w.setTextFormat(Qt.PlainText)
    w.setText(str(value));w.setWordWrap(wrap);w.setFont(font(size,weight,mono))
    w.setStyleSheet('background:transparent;border:none;color:'+color+';')
    return w

def glyph(name,col=MUTED,size=17):
    w=QLabel();w.setStyleSheet('background:transparent;border:none;')
    w.setFixedSize(size,size);w.setAlignment(Qt.AlignCenter)
    w.setPixmap(icon(name,col,size).pixmap(size*2,size*2));w.setScaledContents(True)
    return w

def line(vertical=False):
    w=QFrame();w.setStyleSheet('background:'+LINE+';border:none;')
    if vertical:w.setFixedWidth(1)
    else:w.setFixedHeight(1)
    return w

def button(name='',symbol=None,fn=None,kind='soft',hint='',h=36):
    colors={'primary':(ACCENT,'#493dc3',PAPER,ACCENT),
            'ghost':('transparent','#eef0f6',MUTED,'transparent'),
            'soft':(PAPER,'#f6f7fb','#384057','#dde0e9'),
            'tint':(TINT,'#e4e0ff',ACCENT,'transparent'),
            'alert':('#fff0ef','#ffe4e1','#af3129','transparent')}
    bg,over,fg,border=colors[kind]
    b=QPushButton(('  ' if name and symbol else '')+name);b.setCursor(Qt.PointingHandCursor);b.setFont(font(13,600 if kind=='primary' else 400))
    b.setAutoDefault(False);b.setFixedHeight(h);b.setAccessibleName(name or hint)
    if hint:b.setToolTip(hint)
    if not name:b.setFixedWidth(h)
    if symbol:b.setIcon(icon(symbol,fg,17));b.setIconSize(QSize(17,17))
    b.setStyleSheet("""QPushButton{background:%s;color:%s;border:1px solid %s;border-radius:8px;padding:0 %dpx}
        QPushButton:hover{background:%s} QPushButton:pressed{background:%s}
        QPushButton:focus{border:1px solid #766be3} QPushButton:disabled{background:#eeeef4;color:#7e8596}"""%(bg,fg,border,12 if name else 0,over,over))
    if fn:b.clicked.connect(lambda checked=False:fn())
    return b

def field(placeholder,onchange=None):
    w=QLineEdit();w.setPlaceholderText(placeholder);w.setAccessibleName(placeholder)
    w.setFont(font(13));w.setFixedHeight(36);w.clearAction=w.addAction(icon('x',MUTED,15),QLineEdit.TrailingPosition)
    w.clearAction.setText('清空搜索');w.clearAction.setToolTip('清空搜索')
    w.clearAction.setVisible(False);w.clearAction.triggered.connect(w.clear)
    w.textChanged.connect(lambda text:w.clearAction.setVisible(bool(text)))
    w.setStyleSheet('QLineEdit{border:1px solid #e1e4ec;background:#f8f9fc;border-radius:8px;padding:0 7px;color:#202639;selection-background-color:#665be2;} QLineEdit:focus{border:1px solid #8d84ea;background:white;}')
    search=glyph('search',MUTED,16)
    search.setParent(w);search.setAttribute(Qt.WA_TransparentForMouseEvents);search.move(11,10)
    w.setTextMargins(24,0,0,0)
    if onchange:w.textChanged.connect(onchange)
    return w

def tabs(names):
    w=QTabBar();w.setDrawBase(False);w.setExpanding(False);w.setCursor(Qt.PointingHandCursor)
    w.setFont(font(14,600));w.setFocusPolicy(Qt.StrongFocus)
    for name in names:w.addTab(name)
    w.setStyleSheet("""QTabBar::tab{padding:10px 6px 11px;margin-right:12px;color:#56617b;border:0;border-bottom:2px solid transparent;}
    QTabBar::tab:selected{color:#5244d6;border-bottom:2px solid #6457e2;}
    QTabBar::tab:hover{color:#4238ab;background:#fafaff;}
    QTabBar::tab:selected:focus{color:#483bc9;background:#efeeff;}""")
    return w

@lru_cache(1)
def fluent():
    import qfluentwidgets as fw
    fw.setTheme(fw.Theme.LIGHT,save=False)
    fw.setThemeColor(ACCENT,save=False)
    return fw
def preference(label,initial):
    f=fluent();sw=f.SwitchButton()
    sw.setOnText(label);sw.setOffText(label);sw.setAccessibleName(label);sw.setChecked(initial)
    return sw
