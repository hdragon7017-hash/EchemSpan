"""Lightweight, native workbench surfaces. No data readers or plotting imports."""
from PyQt6.QtCore import QByteArray, QEvent, QPointF, QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import QFrame, QLabel, QPushButton, QSizePolicy, QVBoxLayout

from i18n import tr


class ImportBanner(QFrame):
    """Cache the contour illustration at the actual display resolution."""

    _art = None
    _key = None

    def paintEvent(self, event):
        w, h = self.width(), self.height()
        dpr = self.devicePixelRatioF()
        key = w, h, dpr
        if key != self._key:
            art = QPixmap(round(w*dpr), round(h*dpr))
            art.setDevicePixelRatio(dpr)
            art.fill(Qt.GlobalColor.transparent)
            p = QPainter(art)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            clip = QPainterPath()
            clip.addRoundedRect(QRectF(0, 0, w, h), 16, 16)
            p.setClipPath(clip)
            bg = QLinearGradient(0, h, w, 0)
            bg.setColorAt(0, QColor('#10263D'))
            bg.setColorAt(.48, QColor('#103C50'))
            bg.setColorAt(1, QColor('#075E68'))
            p.fillPath(clip, bg)
            # Sparse reference marks behind a family of flowing contours.
            p.setPen(QPen(QColor(152, 239, 232, 54), 1.4, cap=Qt.PenCapStyle.RoundCap))
            for x in range(w-22, int(w*.43), -22):
                for y in range(17, h, 22):
                    p.drawPoint(x, y)
            start = max(382, w*.34)
            span = w-start
            p.translate(start, 0)
            p.scale(span/700, h/200)
            for k in range(37):
                t = k/36
                curve = QPainterPath(QPointF(-10, 164 + 74*t))
                curve.cubicTo(145, 195-120*t, 188-50*t, 242-170*t, 285+58*t, 94+72*t)
                curve.cubicTo(402+50*t, -84+318*t, 431+89*t, 284-312*t, 552+38*t, 69+56*t)
                curve.cubicTo(617, -36+208*t, 655, 68+77*t, 732, -40+124*t)
                grad = QLinearGradient(0, 0, 700, 0)
                grad.setColorAt(0, QColor(100, 202, 255, 0))
                grad.setColorAt(.37, QColor(93, 190, 245, 100))
                grad.setColorAt(.77, QColor(85, 247, 214, 180))
                grad.setColorAt(1, QColor(160, 255, 234, 105))
                pen = QPen(grad, 1.35 if k % 9 == 0 else .8)
                pen.setCosmetic(False)
                p.setPen(pen)
                p.drawPath(curve)
            p.end()
            self._art, self._key = art, key
        painter = QPainter(self)
        painter.drawPixmap(0, 0, self._art)
        painter.end()


# Small, intentionally schematic method glyphs. Never used on a data canvas.
_CURVES = {
    'tafel': ('#6154BE', 'M2 5C13 11 20 15 26 28Q28 32 30 28C37 15 47 9 58 4'),
    'aurbach': ('#B65B29', 'M2 10L5 24H13L15 5L17 24H24L26 6L28 24H35L37 5L39 24H46L48 5L50 24H56L58 4'),
    'long_ce': ('#2464B2', 'M2 24L5 10L8 12L11 7L16 9L19 7L24 8L29 7L35 9L39 8L43 10L46 9L50 12L53 11L58 26'),
    'cycle_profiles': ('#087F74', 'M2 29C5 10 25 22 43 13Q53 9 56 3M2 6C13 15 42 4 54 23L57 29'),
    'symmetric_cycle': ('#097C94', 'M2 17H5V7H11V25H17V7H23V25H29V7H35V25H41V7H47V25H53V7H58'),
    'symmetric_rate': ('#6958B4', 'M2 16L5 12L9 20L13 12L17 20L21 8L25 24L29 8L33 24L37 3L41 29L45 3L49 29L53 12L57 20'),
    'full_cycling': ('#16794F', 'M2 7Q7 10 15 10L26 11L39 14L50 19L58 28M2 16L10 6L19 5L29 6L37 5L46 6L58 5'),
    'full_rate': ('#BD6037', 'M2 6H11L12 10H21L22 15H31L32 21H41L42 27H50L51 8H58'),
}


class MethodTile(QPushButton):
    """One keyboard-accessible target, including the diagram and caption."""

    def __init__(self, route, title, caption, formats):
        super().__init__(title)
        self.route = route
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setMinimumHeight(136)
        self.setMaximumHeight(186)
        color, path = _CURVES[route]
        self.accent = QColor(color)
        self.curve = QSvgRenderer(QByteArray((
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 60 32">'
            f'<path d="{path}" stroke="{color}" stroke-width="2.2" fill="none" '
            'stroke-linecap="round" stroke-linejoin="round"/></svg>'
        ).encode()), self)
        self.describe(title, caption, formats)

    def describe(self, title, caption, formats):
        self.setText(title)
        self.caption, self.formats = caption, formats
        self.setAccessibleDescription(f'{caption} · {formats}')
        self.setToolTip(f'{title}\n{caption}\n{formats}')
        self.update()

    def sizeHint(self):
        return QSize(220, 155)

    def minimumSizeHint(self):
        return QSize(150, 136)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        active = self.underMouse() or self.hasFocus()
        edge = self.accent if active else QColor('#DCE4EB')
        p.setPen(QPen(edge, 2 if self.hasFocus() else 1))
        p.setBrush(QColor('#EDF6F6' if self.isDown() else '#FFFFFF'))
        p.drawRoundedRect(QRectF(1, 1, w-2, h-2), 12, 12)
        inset = 18 if w >= 210 else 13
        y = round(h*.105)
        tint = QColor(self.accent)
        tint.setAlpha(25 if active else 17)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(tint)
        p.drawRoundedRect(QRectF(inset, y, 60, 34), 8, 8)
        self.curve.render(p, QRectF(inset+8, y+5, 44, 24))
        p.setPen(QPen(edge if active else QColor('#8899AC'), 1.5,
                      cap=Qt.PenCapStyle.RoundCap, join=Qt.PenJoinStyle.RoundJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        arrow = QPainterPath(QPointF(w-inset-12, y+21))
        arrow.lineTo(w-inset-2, y+11)
        arrow.lineTo(w-inset-12, y+11)
        arrow.moveTo(w-inset-2, y+11)
        arrow.lineTo(w-inset-2, y+21)
        p.drawPath(arrow)
        font = self.font()
        for text, size, weight, color, top in (
            (self.text(), 16 if w >= 220 else 14, 700, self.accent if active else QColor('#132941'), .39),
            (self.caption, 13, 400, QColor('#4D6278'), .56),
            (self.formats, 11, 500, QColor('#64768B'), .77),
        ):
            font.setPixelSize(size)
            font.setWeight(QFont.Weight(weight))
            p.setFont(font)
            p.setPen(color)
            lines = p.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, w-2*inset)
            p.drawText(QRectF(inset, h*top, w-2*inset, 22),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, lines)
        p.end()



class PlotPrompt(QFrame):
    """A native child over the empty viewport, never part of the saved figure."""

    def __init__(self, canvas, icon, hint, button, is_empty, choose=None):
        super().__init__(canvas)
        self.setObjectName('plotPrompt')
        self.is_empty = is_empty
        self.source_button = button
        self.setGeometry(canvas.rect())
        box = QVBoxLayout(self)
        box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.setSpacing(7)
        self.badge = QLabel()
        self.badge.setPixmap(icon.pixmap(52, 52))
        self.heading = QLabel(tr('导入数据后显示曲线', 'Import data to view curves'))
        self.heading.setObjectName('promptHeading')
        self.hint = QLabel(hint)
        self.hint.setObjectName('promptHint')
        self.pick = QPushButton(tr('选择文件…', 'Choose files…'))
        self.pick.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pick.clicked.connect(choose or button.click)
        for child in (self.badge, self.heading, self.hint, self.pick):
            box.addWidget(child, 0, Qt.AlignmentFlag.AlignHCenter)
        canvas.installEventFilter(self)
        canvas.mpl_connect('draw_event', self.refresh)
        self.refresh()

    def refresh(self, *_):
        self.setVisible(self.is_empty())
        self.pick.setEnabled(self.source_button.isEnabled())

    def eventFilter(self, widget, event):
        if event.type() == QEvent.Type.Resize:
            self.setGeometry(widget.rect())
            self.badge.setVisible(widget.height() >= 190)
            self.heading.setVisible(widget.height() >= 130)
            self.hint.setVisible(widget.height() >= 100)
        elif event.type() == QEvent.Type.Show:
            self.refresh()
        return False
