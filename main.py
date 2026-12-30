"""SUP 字幕 HDR 调色工具 — 图形界面 (PySide6).

功能：
- 拖入单个或多个 Blu-ray PGS (.sup) 字幕或文件夹
- 自动体检：识别 SDR 护眼压灰 / 标准满白 / 偏暗 HDR，并推荐合适参数
- 实时双画面对比预览（原字幕 vs 转换后模拟效果 + 精确亮度 nits 测量）
- 无损调色转换：SDR → HDR (PQ/BT.2020)、HDR 亮度微调、HDR → SDR 还原
- 可选「近灰锁定纯白」去掉轻微偏绿/偏色
"""

from __future__ import annotations

import os
import sys
import time
from typing import Dict, List, Optional

from PySide6.QtCore import QRectF, QThread, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QDragEnterEvent,
    QDropEvent,
    QFont,
    QFontDatabase,
    QIcon,
    QImage,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

import pgs_hdr_core as core

APP_TITLE = "SUP 字幕 HDR 调色工具 v1.3.1"


def _resource_path(rel_path: str) -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, rel_path)

DARK_STYLESHEET = """
QWidget {
    background-color: #181A1F;
    color: #E5E7EB;
    font-family: "Microsoft YaHei UI", "Microsoft YaHei", sans-serif;
    font-size: 9pt;
}
QGroupBox {
    background-color: #22252C;
    border: 1px solid #30343F;
    border-radius: 8px;
    margin-top: 11px;
    padding: 16px 12px 12px 12px;
    font-weight: bold;
    color: #F3F4F6;
}
QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 12px;
    padding: 0 6px;
    background-color: #22252C;
    color: #93C5FD;
}
QStackedWidget, QStackedWidget > QWidget {
    background-color: transparent;
}
QLabel {
    background-color: transparent;
}
QPushButton {
    background-color: #2D323E;
    border: 1px solid #3E4452;
    border-radius: 6px;
    padding: 5px 12px;
    color: #F3F4F6;
}
QPushButton:hover {
    background-color: #383F4E;
    border-color: #525B70;
}
QPushButton:pressed {
    background-color: #232731;
}
QPushButton:disabled {
    color: #6B7280;
    background-color: #1F2229;
    border-color: #2B2F39;
}
QPushButton#primaryBtn {
    background-color: #2563EB;
    border: 1px solid #3B82F6;
    color: #FFFFFF;
    font-weight: bold;
    padding: 7px 20px;
    font-size: 10pt;
}
QPushButton#primaryBtn:hover {
    background-color: #3B82F6;
}
QPushButton#primaryBtn:disabled {
    background-color: #1E3A5F;
    border-color: #2B4B75;
    color: #9CA3AF;
}
QPushButton#presetBtn {
    background-color: #262B36;
    border: 1px solid #374151;
    padding: 4px 10px;
    font-size: 8.5pt;
}
QPushButton#presetBtn:hover {
    background-color: #1E3A5F;
    border-color: #3B82F6;
    color: #DBEAFE;
}
QListWidget {
    background-color: #15171C;
    border: 1px solid #30343F;
    border-radius: 6px;
    padding: 3px;
    outline: none;
}
QListWidget::item {
    padding: 6px 8px;
    border-radius: 4px;
}
QListWidget::item:selected {
    background-color: #1D4ED8;
    color: #FFFFFF;
}
QListWidget::item:hover:!selected {
    background-color: #262A34;
}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {
    background-color: #15171C;
    border: 1px solid #374151;
    border-radius: 5px;
    padding: 4px 8px;
    color: #F3F4F6;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {
    border-color: #3B82F6;
}
QComboBox {
    padding-right: 18px;
}
QComboBox QAbstractItemView {
    background-color: #22252C;
    border: 1px solid #3B82F6;
    selection-background-color: #1D4ED8;
}
QSpinBox, QDoubleSpinBox {
    padding-right: 16px;
}
QCheckBox, QRadioButton {
    background-color: transparent;
    spacing: 7px;
    color: #E5E7EB;
}
QRadioButton::indicator {
    width: 14px;
    height: 14px;
    border-radius: 9px;
    border: 2px solid #64748B;
    background-color: #15171C;
}
QRadioButton::indicator:checked {
    width: 10px;
    height: 10px;
    border-radius: 9px;
    border: 4px solid #3B82F6;
    background-color: #F8FAFC;
}
QCheckBox::indicator {
    width: 14px;
    height: 14px;
    border-radius: 4px;
    border: 1.5px solid #64748B;
    background-color: #15171C;
}
QCheckBox::indicator:checked {
    border: 1.5px solid #3B82F6;
    background-color: #2563EB;
}
QSlider::groove:horizontal {
    height: 6px;
    background: #15171C;
    border: 1px solid #374151;
    border-radius: 3px;
}
QSlider::sub-page:horizontal {
    background: #3B82F6;
    border-radius: 3px;
}
QSlider::handle:horizontal {
    background: #F3F4F6;
    border: 2px solid #3B82F6;
    width: 14px;
    height: 14px;
    margin: -5px 0;
    border-radius: 8px;
}
QProgressBar {
    background-color: #15171C;
    border: 1px solid #374151;
    border-radius: 6px;
    text-align: center;
    height: 22px;
    color: #F3F4F6;
}
QProgressBar::chunk {
    background-color: #2563EB;
    border-radius: 5px;
}
QFrame#previewBox {
    background-color: #08090C;
    border: 1px solid #30343F;
    border-radius: 6px;
}
QFrame#advPanel {
    background-color: #1A1D24;
    border: 1px solid #2E3440;
    border-radius: 6px;
}
QWidget#advWrap {
    background-color: transparent;
}
QPushButton#advToggleBtn {
    background-color: #232732;
    border: 1px solid #374151;
    border-radius: 6px;
    padding: 3px 10px;
    font-size: 8.5pt;
    color: #9CA3AF;
}
QPushButton#advToggleBtn:hover {
    background-color: #2D3342;
    border-color: #4B5563;
    color: #E5E7EB;
}
QPushButton#advToggleBtn:checked {
    background-color: #1E293B;
    border-color: #3B82F6;
    color: #93C5FD;
}
"""


def _rating_badge(nits: float) -> tuple[str, str]:
    """Return (text, css_color) for a measured HDR luminance value."""
    if nits < 90:
        return (f"偏暗 ({nits:.0f} nits)", "#F87171")
    if nits < 130:
        return (f"柔和 ({nits:.0f} nits)", "#FBBF24")
    if nits <= 235:
        return (f"舒适透亮 ({nits:.0f} nits)", "#34D399")
    if nits <= 480:
        return (f"高亮特效 ({nits:.0f} nits)", "#60A5FA")
    return (f"偏亮刺眼 ({nits:.0f} nits)", "#FB923C")


class AnalyzeWorker(QThread):
    finished_ok = Signal(str, object)
    failed = Signal(str, str)

    def __init__(self, path: str):
        super().__init__()
        self.path = path

    def run(self) -> None:
        try:
            analysis = core.analyze_sup_file(self.path, max_samples=10)
            self.finished_ok.emit(self.path, analysis)
        except Exception as exc:
            self.failed.emit(self.path, str(exc))


class CalibrationSwatchRow(QWidget):
    """4-color split-pill calibration swatch bar (White, Yellow, Blue, Gray)."""

    def __init__(self, row_label: str = "HDR10", parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._label = row_label
        self._swatches: List[tuple[tuple[int, int, int], tuple[int, int, int]]] = []
        self._pq = 148
        self._y = 143
        self.setFixedHeight(26)

    def set_data(
        self,
        row_label: str,
        swatches: List[tuple[tuple[int, int, int], tuple[int, int, int]]],
        pq_val: int,
        y_val: int,
    ) -> None:
        self._label = row_label
        self._swatches = swatches
        self._pq = pq_val
        self._y = y_val
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = float(self.width())
        h = float(self.height())

        # Left label
        label_w = 54.0
        p.setPen(QColor("#9CA3AF"))
        f = QFont("Microsoft YaHei UI", 8)
        f.setBold(True)
        p.setFont(f)
        p.drawText(QRectF(0, 0, label_w, h), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self._label)

        # Right PQ / Y readout
        readout_w = 104.0
        f_mono = QFont("Consolas", 8)
        p.setFont(f_mono)
        p.setPen(QColor("#CBD5E1"))
        p.drawText(
            QRectF(w - readout_w, 0, readout_w, h),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
            f"PQ {self._pq:3d} · Y {self._y:3d}",
        )

        # 4 split pills between label and readout
        area_x = label_w + 6.0
        area_w = max(80.0, w - label_w - readout_w - 14.0)
        gap = 8.0
        pill_w = (area_w - 3.0 * gap) / 4.0
        pill_h = 14.0
        pill_y = (h - pill_h) * 0.5
        rad = pill_h * 0.5

        for idx, pair in enumerate(self._swatches[:4]):
            conv_rgb, orig_rgb = pair
            px = area_x + idx * (pill_w + gap)
            rect = QRectF(px, pill_y, pill_w, pill_h)
            clip_path = QPainterPath()
            clip_path.addRoundedRect(rect, rad, rad)
            p.save()
            p.setClipPath(clip_path)
            p.fillRect(QRectF(px, pill_y, pill_w * 0.5, pill_h), QColor(*conv_rgb))
            p.fillRect(QRectF(px + pill_w * 0.5, pill_y, pill_w * 0.5, pill_h), QColor(*orig_rgb))
            p.restore()
            p.setPen(QPen(QColor("#475569"), 1.0))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(rect, rad, rad)
        p.end()


class ConvertWorker(QThread):
    progress = Signal(int, str)          # overall percent (0..100), status text
    finished_all = Signal(list, list)    # successes, errors

    def __init__(self, jobs: List[tuple[str, str, core.ConvertConfig]]):
        super().__init__()
        self.jobs = jobs
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        successes = []
        errors = []
        total_jobs = len(self.jobs)
        for idx, (src, dst, cfg) in enumerate(self.jobs):
            if self._cancel:
                break
            name = os.path.basename(dst)
            t0 = time.perf_counter()

            def _cb(done: int, tot: int) -> None:
                frac = (idx + (done / max(1, tot))) / max(1, total_jobs)
                pct = int(round(frac * 100))
                self.progress.emit(pct, f"正在转换 [{idx + 1}/{total_jobs}]：{name}")

            try:
                res = core.convert_sup_file(
                    src,
                    dst,
                    cfg,
                    progress_cb=_cb,
                    cancel_check=lambda: self._cancel,
                )
                res["elapsed"] = time.perf_counter() - t0
                successes.append(res)
            except Exception as exc:
                errors.append((src, str(exc)))
        self.finished_all.emit(successes, errors)


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(APP_TITLE)
        self.setAcceptDrops(True)
        self.resize(1260, 865)
        self.setMinimumSize(1120, 760)

        self._files: List[str] = []
        self._analyses: Dict[str, core.SupAnalysis] = {}
        self._current_analysis: Optional[core.SupAnalysis] = None
        self._analyze_worker: Optional[AnalyzeWorker] = None
        self._convert_worker: Optional[ConvertWorker] = None
        self._last_output_dir: Optional[str] = None
        self._updating_links = False
        self._suffix_user_edited = False

        self._build_ui()
        self._connect_signals()
        self._update_suffix_auto()
        self._update_adv_panel_visibility()
        self._update_adv_toggle_label()
        self._center_on_screen()

    def _center_on_screen(self) -> None:
        screen = QApplication.primaryScreen()
        if screen:
            geo = screen.availableGeometry()
            x = geo.x() + (geo.width() - self.width()) // 2
            y = geo.y() + (geo.height() - self.height()) // 2
            self.move(max(0, x), max(0, y))

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(14, 10, 14, 12)
        root.setSpacing(10)

        # Header bar
        hdr = QHBoxLayout()
        title = QLabel("SUP 字幕 HDR 调色工具")
        title.setStyleSheet("font-size: 14pt; font-weight: bold; color: #F9FAFB;")
        subtitle = QLabel("蓝光 PGS (.sup) 无损调色台 · 自动体检推荐亮度 · 实时对比预览 · 智能防跳帧")
        subtitle.setStyleSheet("color: #9CA3AF; font-size: 9pt;")
        hdr_text = QVBoxLayout()
        hdr_text.setSpacing(1)
        hdr_text.addWidget(title)
        hdr_text.addWidget(subtitle)
        hdr.addLayout(hdr_text)
        hdr.addStretch()
        tip = QLabel("支持直接拖入 .sup 文件或文件夹")
        tip.setStyleSheet(
            "color: #93C5FD; background-color: #1E293B; border: 1px solid #334155;"
            "border-radius: 12px; padding: 4px 12px; font-size: 8.5pt;"
        )
        hdr.addWidget(tip)
        root.addLayout(hdr)

        # Main 2-column split
        body = QHBoxLayout()
        body.setSpacing(12)
        root.addLayout(body, 1)

        # ---------------- LEFT COLUMN ----------------
        left = QVBoxLayout()
        left.setSpacing(8)
        left_wrap = QWidget()
        left_wrap.setLayout(left)
        left_wrap.setFixedWidth(365)
        body.addWidget(left_wrap)

        # Card 1: File list
        gb_files = QGroupBox("1. 字幕文件列表")
        vf = QVBoxLayout(gb_files)
        vf.setSpacing(6)
        btn_row = QHBoxLayout()
        btn_row.setSpacing(5)
        self.btn_add_files = QPushButton("添加 .sup")
        self.btn_add_dir = QPushButton("添加文件夹")
        self.btn_remove = QPushButton("移除")
        self.btn_clear = QPushButton("清空")
        for b in (self.btn_add_files, self.btn_add_dir, self.btn_remove, self.btn_clear):
            btn_row.addWidget(b)
        vf.addLayout(btn_row)

        self.list_files = QListWidget()
        self.list_files.setMinimumHeight(190)
        self.list_files.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_files.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        vf.addWidget(self.list_files, 1)
        self.lbl_file_hint = QLabel("提示：点击列表中任意字幕可立即体检并实时预览。")
        self.lbl_file_hint.setStyleSheet("color: #9CA3AF; font-size: 8pt; padding-top: 2px;")
        vf.addWidget(self.lbl_file_hint)
        left.addWidget(gb_files, 1)

        # Card 2: Auto Analysis
        gb_diag = QGroupBox("2. 字幕自动体检")
        vd = QVBoxLayout(gb_diag)
        vd.setSpacing(5)
        self.lbl_diag_res = QLabel("分辨率：—    总帧数：—    调色板：—")
        self.lbl_diag_res.setStyleSheet("color: #D1D5DB;")
        self.lbl_diag_y = QLabel("最高亮度 Y：—    正文主亮度 Y：—")
        self.lbl_diag_y.setStyleSheet("color: #D1D5DB;")
        self.lbl_diag_timing = QLabel("帧时序：—")
        self.lbl_diag_timing.setWordWrap(True)
        self.lbl_diag_timing.setStyleSheet("color: #9CA3AF; font-size: 8.5pt;")
        self.lbl_diag_msg = QLabel("请先添加或拖入一个 .sup 字幕文件。")
        self.lbl_diag_msg.setWordWrap(True)
        self.lbl_diag_msg.setStyleSheet(
            "color: #FCD34D; background-color: #1A1D24; border: 1px solid #30343F;"
            "border-radius: 5px; padding: 6px 8px;"
        )
        self.btn_apply_rec = QPushButton("一键应用智能推荐参数")
        self.btn_apply_rec.setEnabled(False)
        vd.addWidget(self.lbl_diag_res)
        vd.addWidget(self.lbl_diag_y)
        vd.addWidget(self.lbl_diag_timing)
        vd.addWidget(self.lbl_diag_msg)
        vd.addWidget(self.btn_apply_rec)
        left.addWidget(gb_diag)

        # Card 3: Output settings
        gb_out = QGroupBox("3. 输出设置（绝不覆盖原文件）")
        vo = QVBoxLayout(gb_out)
        vo.setSpacing(6)
        self.rb_out_same = QRadioButton("输出到原文件同目录")
        self.rb_out_custom = QRadioButton("输出到自定义目录：")
        self.rb_out_same.setChecked(True)
        vo.addWidget(self.rb_out_same)
        vo.addWidget(self.rb_out_custom)
        dir_row = QHBoxLayout()
        self.edit_out_dir = QLineEdit()
        self.edit_out_dir.setPlaceholderText("请选择输出文件夹...")
        self.edit_out_dir.setEnabled(False)
        self.btn_browse_out = QPushButton("浏览...")
        self.btn_browse_out.setEnabled(False)
        dir_row.addWidget(self.edit_out_dir, 1)
        dir_row.addWidget(self.btn_browse_out)
        vo.addLayout(dir_row)

        sfx_row = QHBoxLayout()
        sfx_row.addWidget(QLabel("文件名后缀："))
        self.edit_suffix = QLineEdit()
        self.btn_reset_suffix = QPushButton("自动")
        self.btn_reset_suffix.setFixedWidth(52)
        sfx_row.addWidget(self.edit_suffix, 1)
        sfx_row.addWidget(self.btn_reset_suffix)
        vo.addLayout(sfx_row)
        left.addWidget(gb_out)

        # ---------------- RIGHT COLUMN ----------------
        right = QVBoxLayout()
        right.setSpacing(8)
        body.addLayout(right, 1)

        # Card 4: Live Side-by-Side Preview
        gb_prev = QGroupBox("实时对比预览（右侧按 203 nits 桌面标准模拟亮度差异）")
        vp = QVBoxLayout(gb_prev)
        vp.setSpacing(7)

        ctrl_row = QHBoxLayout()
        ctrl_row.addWidget(QLabel("预览画面："))
        self.combo_frames = QComboBox()
        self.combo_frames.setMinimumWidth(210)
        ctrl_row.addWidget(self.combo_frames, 1)
        self.btn_prev_frame = QPushButton("上一帧")
        self.btn_next_frame = QPushButton("下一帧")
        ctrl_row.addWidget(self.btn_prev_frame)
        ctrl_row.addWidget(self.btn_next_frame)
        ctrl_row.addSpacing(8)
        ctrl_row.addWidget(QLabel("背景："))
        self.combo_bg = QComboBox()
        self.combo_bg.addItem("深黑影院", "#08090C")
        self.combo_bg.addItem("深红底测试", "#7A0006")
        self.combo_bg.addItem("深灰测试", "#2D313A")
        ctrl_row.addWidget(self.combo_bg)
        vp.addLayout(ctrl_row)

        canvases = QHBoxLayout()
        canvases.setSpacing(10)

        # Original canvas
        orig_col = QVBoxLayout()
        orig_col.setSpacing(4)
        self.lbl_orig_title = QLabel("原字幕（原始调色板）")
        self.lbl_orig_title.setStyleSheet("color: #9CA3AF; font-weight: bold;")
        self.box_orig = QFrame()
        self.box_orig.setObjectName("previewBox")
        self.box_orig.setMinimumHeight(175)
        box_orig_l = QVBoxLayout(self.box_orig)
        box_orig_l.setContentsMargins(10, 10, 10, 10)
        self.lbl_orig_img = QLabel("添加 .sup 后自动显示字幕画面")
        self.lbl_orig_img.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_orig_img.setStyleSheet("color: #6B7280;")
        box_orig_l.addWidget(self.lbl_orig_img)
        self.lbl_orig_info = QLabel("—")
        self.lbl_orig_info.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_orig_info.setStyleSheet("color: #9CA3AF; font-size: 8.5pt;")
        orig_col.addWidget(self.lbl_orig_title)
        orig_col.addWidget(self.box_orig, 1)
        orig_col.addWidget(self.lbl_orig_info)
        canvases.addLayout(orig_col, 1)

        # Converted canvas
        new_col = QVBoxLayout()
        new_col.setSpacing(4)
        self.lbl_new_title = QLabel("转换后预览（HDR PQ 模拟）")
        self.lbl_new_title.setStyleSheet("color: #60A5FA; font-weight: bold;")
        self.box_new = QFrame()
        self.box_new.setObjectName("previewBox")
        self.box_new.setMinimumHeight(175)
        box_new_l = QVBoxLayout(self.box_new)
        box_new_l.setContentsMargins(10, 10, 10, 10)
        self.lbl_new_img = QLabel("调整下方滑块可实时对比亮度变化")
        self.lbl_new_img.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_new_img.setStyleSheet("color: #6B7280;")
        box_new_l.addWidget(self.lbl_new_img)
        self.lbl_new_info = QLabel("—")
        self.lbl_new_info.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_new_info.setStyleSheet("color: #9CA3AF; font-size: 8.5pt;")
        new_col.addWidget(self.lbl_new_title)
        new_col.addWidget(self.box_new, 1)
        new_col.addWidget(self.lbl_new_info)
        canvases.addLayout(new_col, 1)

        vp.addLayout(canvases, 1)
        right.addWidget(gb_prev, 1)

        # Card 5: Parameters
        gb_params = QGroupBox("调色模式与亮度参数")
        gb_params.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        vpa = QVBoxLayout(gb_params)
        vpa.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        vpa.setSpacing(8)

        mode_row = QHBoxLayout()
        self.rb_mode_s2h = QRadioButton("SDR → HDR (推荐 · 灰阶最平滑)")
        self.rb_mode_hadj = QRadioButton("HDR 亮度微调 (直接拉亮/压暗)")
        self.rb_mode_h2s = QRadioButton("HDR → SDR 还原")
        self.rb_mode_s2h.setChecked(True)
        self.mode_group = QButtonGroup(self)
        self.mode_group.addButton(self.rb_mode_s2h, 0)
        self.mode_group.addButton(self.rb_mode_hadj, 1)
        self.mode_group.addButton(self.rb_mode_h2s, 2)
        mode_row.addWidget(self.rb_mode_s2h)
        mode_row.addSpacing(12)
        mode_row.addWidget(self.rb_mode_hadj)
        mode_row.addSpacing(12)
        mode_row.addWidget(self.rb_mode_h2s)
        mode_row.addStretch()
        vpa.addLayout(mode_row)

        self.stack_params = QStackedWidget()
        self.stack_params.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        vpa.addWidget(self.stack_params)

        # Page 0: SDR -> HDR (minimal core sliders; advanced calibration sits in collapsible panel)
        p0 = QWidget()
        p0l = QVBoxLayout(p0)
        p0l.setContentsMargins(0, 4, 0, 0)
        p0l.setSpacing(8)

        # Peak nits slider
        s1_row = QHBoxLayout()
        l_peak = QLabel("白点峰值亮度 (Peak)：")
        l_peak.setFixedWidth(155)
        self.slider_peak = QSlider(Qt.Orientation.Horizontal)
        self.slider_peak.setRange(100, 1500)
        self.slider_peak.setValue(584)
        self.spin_peak = QSpinBox()
        self.spin_peak.setRange(100, 1500)
        self.spin_peak.setValue(584)
        self.spin_peak.setSuffix(" nits")
        self.spin_peak.setFixedWidth(108)
        s1_row.addWidget(l_peak)
        s1_row.addWidget(self.slider_peak, 1)
        s1_row.addWidget(self.spin_peak)
        p0l.addLayout(s1_row)

        # Target dialogue nits slider (linked)
        s2_row = QHBoxLayout()
        l_dlg = QLabel("目标正文亮度 (联动)：")
        l_dlg.setFixedWidth(155)
        self.slider_dlg = QSlider(Qt.Orientation.Horizontal)
        self.slider_dlg.setRange(80, 400)
        self.slider_dlg.setValue(203)
        self.spin_dlg = QSpinBox()
        self.spin_dlg.setRange(80, 400)
        self.spin_dlg.setValue(203)
        self.spin_dlg.setSuffix(" nits")
        self.spin_dlg.setFixedWidth(108)
        s2_row.addWidget(l_dlg)
        s2_row.addWidget(self.slider_dlg, 1)
        s2_row.addWidget(self.spin_dlg)
        p0l.addLayout(s2_row)
        p0l.addStretch()

        self.stack_params.addWidget(p0)

        # Page 1: HDR Adjust
        p1 = QWidget()
        p1l = QVBoxLayout(p1)
        p1l.setContentsMargins(0, 4, 0, 0)
        p1l.setSpacing(8)

        g1_row = QHBoxLayout()
        l_gain = QLabel("亮度倍率 (Gain)：")
        l_gain.setFixedWidth(155)
        self.slider_gain = QSlider(Qt.Orientation.Horizontal)
        self.slider_gain.setRange(30, 400)
        self.slider_gain.setValue(297)
        self.spin_gain = QDoubleSpinBox()
        self.spin_gain.setRange(0.30, 4.00)
        self.spin_gain.setSingleStep(0.05)
        self.spin_gain.setValue(2.97)
        self.spin_gain.setPrefix("× ")
        self.spin_gain.setFixedWidth(108)
        g1_row.addWidget(l_gain)
        g1_row.addWidget(self.slider_gain, 1)
        g1_row.addWidget(self.spin_gain)
        p1l.addLayout(g1_row)

        g2_row = QHBoxLayout()
        l_hdlg = QLabel("目标正文亮度 (联动)：")
        l_hdlg.setFixedWidth(155)
        self.slider_hdlg = QSlider(Qt.Orientation.Horizontal)
        self.slider_hdlg.setRange(80, 400)
        self.slider_hdlg.setValue(203)
        self.spin_hdlg = QSpinBox()
        self.spin_hdlg.setRange(80, 400)
        self.spin_hdlg.setValue(203)
        self.spin_hdlg.setSuffix(" nits")
        self.spin_hdlg.setFixedWidth(108)
        g2_row.addWidget(l_hdlg)
        g2_row.addWidget(self.slider_hdlg, 1)
        g2_row.addWidget(self.spin_hdlg)
        p1l.addLayout(g2_row)

        lbl_hnote = QLabel("注：若已有高灰阶 SDR 源，优先用「SDR → HDR」模式，渐变更平滑；倍率设为 ×1.00 可仅做防跳帧修复。")
        lbl_hnote.setStyleSheet("color: #9CA3AF; font-size: 8.5pt;")
        p1l.addWidget(lbl_hnote)
        p1l.addStretch()
        self.stack_params.addWidget(p1)

        # Page 2: HDR -> SDR
        p2 = QWidget()
        p2l = QVBoxLayout(p2)
        p2l.setContentsMargins(0, 4, 0, 0)
        p2l.setSpacing(8)

        r1_row = QHBoxLayout()
        l_ref = QLabel("参考白亮度 (映射100%)：")
        l_ref.setFixedWidth(155)
        self.slider_sdr_ref = QSlider(Qt.Orientation.Horizontal)
        self.slider_sdr_ref.setRange(100, 500)
        self.slider_sdr_ref.setValue(203)
        self.spin_sdr_ref = QSpinBox()
        self.spin_sdr_ref.setRange(100, 500)
        self.spin_sdr_ref.setValue(203)
        self.spin_sdr_ref.setSuffix(" nits")
        self.spin_sdr_ref.setFixedWidth(108)
        r1_row.addWidget(l_ref)
        r1_row.addWidget(self.slider_sdr_ref, 1)
        r1_row.addWidget(self.spin_sdr_ref)
        p2l.addLayout(r1_row)
        p2l.addStretch()
        self.stack_params.addWidget(p2)

        # Shared options row across all 3 modes + collapsible advanced toggle
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet("color: #30343F; background-color: #30343F; max-height: 1px;")
        vpa.addWidget(sep)

        shared_row = QHBoxLayout()
        shared_row.setSpacing(18)
        self.chk_pure_white = QCheckBox("近灰锁定纯白（去除轻微偏绿/偏色）")
        self.chk_fix_timing = QCheckBox("防 MKV 1ms 跳帧（精确帧网格对齐 -1ms）")
        self.chk_fix_timing.setToolTip(
            "修复按 23.976 等近似帧率生成、导致封装进 MKV 后逐帧动效卡顿跳帧的时间码漂移"
        )
        shared_row.addWidget(self.chk_pure_white)
        shared_row.addWidget(self.chk_fix_timing)
        shared_row.addStretch()
        self.btn_toggle_adv = QPushButton("高级调色 ▼")
        self.btn_toggle_adv.setObjectName("advToggleBtn")
        self.btn_toggle_adv.setCheckable(True)
        self.btn_toggle_adv.setChecked(False)
        self.btn_toggle_adv.setToolTip("展开或收起 DV 双出、实机预设、饱和度、中间调、色域伽马与四色对照条")
        shared_row.addWidget(self.btn_toggle_adv)
        vpa.addLayout(shared_row)

        # Collapsible advanced calibration panel (collapsed by default)
        self.panel_advanced = QFrame()
        self.panel_advanced.setObjectName("advPanel")
        self.panel_advanced.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.panel_advanced.setVisible(False)
        adv_v = QVBoxLayout(self.panel_advanced)
        adv_v.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        adv_v.setContentsMargins(8, 6, 8, 6)
        adv_v.setSpacing(5)

        # Advanced controls for SDR -> HDR
        self.adv_s2h_wrap = QWidget()
        self.adv_s2h_wrap.setObjectName("advWrap")
        self.adv_s2h_wrap.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        adv_s2h_l = QVBoxLayout(self.adv_s2h_wrap)
        adv_s2h_l.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        adv_s2h_l.setContentsMargins(0, 0, 0, 0)
        adv_s2h_l.setSpacing(5)

        spec_row = QHBoxLayout()
        spec_row.setSpacing(6)
        spec_row.addWidget(QLabel("规格："))
        self.chk_out_hdr10 = QCheckBox("HDR10")
        self.chk_out_hdr10.setChecked(True)
        self.chk_out_dv = QCheckBox("Dolby Vision")
        self.chk_out_dv.setChecked(False)
        self.lbl_dual_badge = QLabel("×2")
        self.lbl_dual_badge.setStyleSheet(
            "color: #93C5FD; background-color: #1E3A5F; border: 1px solid #3B82F6;"
            "border-radius: 9px; padding: 1px 6px; font-size: 8pt; font-weight: bold;"
        )
        self.lbl_dual_badge.setVisible(False)
        spec_row.addWidget(self.chk_out_hdr10)
        spec_row.addWidget(self.chk_out_dv)
        spec_row.addWidget(self.lbl_dual_badge)
        spec_row.addSpacing(4)
        spec_row.addWidget(QLabel("预览："))
        self.combo_preview_spec = QComboBox()
        self.combo_preview_spec.addItem("HDR10", "hdr10")
        self.combo_preview_spec.addItem("DV", "dv")
        self.combo_preview_spec.setFixedWidth(92)
        self.combo_preview_spec.setEnabled(False)
        spec_row.addWidget(self.combo_preview_spec)
        spec_row.addSpacing(4)
        spec_row.addWidget(QLabel("预设："))
        self.combo_hdr_preset = QComboBox()
        self.combo_hdr_preset.addItem("智能推荐 · ITU 203 nits (透亮)", (203.0, 1.00, 1.00, "dlg"))
        self.combo_hdr_preset.addItem("OPPO 203 HDR10 (180·1.05·0.96)", (180.0, 1.05, 0.96, "dlg"))
        self.combo_hdr_preset.addItem("影院暗室柔和 (150·1.00·1.00)", (150.0, 1.00, 1.00, "dlg"))
        self.combo_hdr_preset.addItem("OPPO 203 DV (110·1.15·0.92)", (110.0, 1.15, 0.92, "dlg"))
        self.combo_hdr_preset.addItem("纯白满幅 203 nits (Peak=203)", (203.0, 1.00, 1.00, "peak"))
        self.combo_hdr_preset.setMinimumWidth(140)
        self.combo_hdr_preset.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        spec_row.addWidget(self.combo_hdr_preset, 1)
        adv_s2h_l.addLayout(spec_row)

        adv0 = QHBoxLayout()
        adv0.setSpacing(5)
        adv0.addWidget(QLabel("饱和度："))
        self.spin_sat = QDoubleSpinBox()
        self.spin_sat.setRange(0.70, 1.50)
        self.spin_sat.setSingleStep(0.01)
        self.spin_sat.setValue(1.00)
        self.spin_sat.setFixedWidth(74)
        adv0.addWidget(self.spin_sat)
        adv0.addSpacing(4)
        adv0.addWidget(QLabel("中间调："))
        self.spin_mid = QDoubleSpinBox()
        self.spin_mid.setRange(0.80, 1.20)
        self.spin_mid.setSingleStep(0.01)
        self.spin_mid.setValue(1.00)
        self.spin_mid.setFixedWidth(74)
        adv0.addWidget(self.spin_mid)
        adv0.addSpacing(4)
        adv0.addWidget(QLabel("伽马："))
        self.combo_in_gamma = QComboBox()
        self.combo_in_gamma.addItem("2.4 (BT.1886)", 2.4)
        self.combo_in_gamma.addItem("2.2 (常用)", 2.2)
        self.combo_in_gamma.setMinimumWidth(112)
        adv0.addWidget(self.combo_in_gamma)
        adv0.addSpacing(4)
        adv0.addWidget(QLabel("色域："))
        self.combo_in_matrix = QComboBox()
        self.combo_in_matrix.addItem("BT.709", "bt709")
        self.combo_in_matrix.addItem("BT.601", "bt601")
        self.combo_in_matrix.setMinimumWidth(78)
        adv0.addWidget(self.combo_in_matrix)
        adv0.addSpacing(4)
        self.chk_to_bt2020 = QCheckBox("BT.2020")
        self.chk_to_bt2020.setChecked(True)
        adv0.addWidget(self.chk_to_bt2020)
        adv0.addStretch()
        adv_s2h_l.addLayout(adv0)

        # Collapsible DV secondary calibration row (shown when Dolby Vision is checked)
        self.widget_dv_row = QWidget()
        self.widget_dv_row.setObjectName("advWrap")
        self.widget_dv_row.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        dv_l = QHBoxLayout(self.widget_dv_row)
        dv_l.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        dv_l.setContentsMargins(0, 1, 0, 0)
        dv_l.setSpacing(5)
        lbl_dv = QLabel("DV 标定：")
        lbl_dv.setStyleSheet("color: #60A5FA; font-weight: bold;")
        dv_l.addWidget(lbl_dv)
        self.combo_dv_preset = QComboBox()
        self.combo_dv_preset.addItem("OPPO 203 DV (110·1.15·0.92)", (110, 1.15, 0.92))
        self.combo_dv_preset.addItem("明亮 DV (130·1.10·0.94)", (130, 1.10, 0.94))
        self.combo_dv_preset.addItem("暗室 DV (95·1.15·0.90)", (95, 1.15, 0.90))
        self.combo_dv_preset.setMinimumWidth(140)
        self.combo_dv_preset.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        dv_l.addWidget(self.combo_dv_preset, 1)
        dv_l.addWidget(QLabel("正文："))
        self.spin_dv_nits = QSpinBox()
        self.spin_dv_nits.setRange(60, 260)
        self.spin_dv_nits.setValue(110)
        self.spin_dv_nits.setSuffix(" nit")
        self.spin_dv_nits.setFixedWidth(84)
        dv_l.addWidget(self.spin_dv_nits)
        dv_l.addWidget(QLabel("饱和度："))
        self.spin_dv_sat = QDoubleSpinBox()
        self.spin_dv_sat.setRange(0.70, 1.50)
        self.spin_dv_sat.setSingleStep(0.01)
        self.spin_dv_sat.setValue(1.15)
        self.spin_dv_sat.setFixedWidth(68)
        dv_l.addWidget(self.spin_dv_sat)
        dv_l.addWidget(QLabel("中间调："))
        self.spin_dv_mid = QDoubleSpinBox()
        self.spin_dv_mid.setRange(0.80, 1.20)
        self.spin_dv_mid.setSingleStep(0.01)
        self.spin_dv_mid.setValue(0.92)
        self.spin_dv_mid.setFixedWidth(68)
        dv_l.addWidget(self.spin_dv_mid)
        self.widget_dv_row.setVisible(False)
        adv_s2h_l.addWidget(self.widget_dv_row)

        adv_v.addWidget(self.adv_s2h_wrap)

        # Advanced controls for HDR -> SDR
        self.adv_h2s_wrap = QWidget()
        self.adv_h2s_wrap.setObjectName("advWrap")
        self.adv_h2s_wrap.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        adv2 = QHBoxLayout(self.adv_h2s_wrap)
        adv2.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        adv2.setContentsMargins(0, 0, 0, 0)
        adv2.addWidget(QLabel("目标伽马："))
        self.combo_out_gamma = QComboBox()
        self.combo_out_gamma.addItem("2.4 (BT.1886 标准)", 2.4)
        self.combo_out_gamma.addItem("2.2 (PC 常用)", 2.2)
        adv2.addWidget(self.combo_out_gamma)
        adv2.addSpacing(12)
        self.chk_to_bt709 = QCheckBox("转回 BT.709 标准色域")
        self.chk_to_bt709.setChecked(True)
        adv2.addWidget(self.chk_to_bt709)
        adv2.addStretch()
        self.adv_h2s_wrap.setVisible(False)
        adv_v.addWidget(self.adv_h2s_wrap)

        # Live 4-color calibration swatch bars (White / Yellow / Blue / Gray)
        self.swatch_hdr = CalibrationSwatchRow("HDR10")
        self.swatch_dv = CalibrationSwatchRow("DV")
        self.swatch_dv.setVisible(False)
        adv_v.addWidget(self.swatch_hdr)
        adv_v.addWidget(self.swatch_dv)

        vpa.addWidget(self.panel_advanced)

        right.addWidget(gb_params)

        # Bottom execution bar
        bar = QHBoxLayout()
        bar.setSpacing(10)
        self.progress = QProgressBar()
        self.progress.setValue(0)
        self.lbl_status = QLabel("就绪")
        self.lbl_status.setStyleSheet("color: #9CA3AF;")
        self.lbl_status.setMinimumWidth(200)
        self.btn_open_out = QPushButton("打开输出目录")
        self.btn_open_out.setEnabled(False)
        self.btn_convert = QPushButton("开始批量转换")
        self.btn_convert.setObjectName("primaryBtn")
        self.btn_convert.setEnabled(False)
        bar.addWidget(self.lbl_status)
        bar.addWidget(self.progress, 1)
        bar.addWidget(self.btn_open_out)
        bar.addWidget(self.btn_convert)
        root.addLayout(bar)

    def _connect_signals(self) -> None:
        self.btn_add_files.clicked.connect(self._on_add_files)
        self.btn_add_dir.clicked.connect(self._on_add_dir)
        self.btn_remove.clicked.connect(self._on_remove_selected)
        self.btn_clear.clicked.connect(self._on_clear_files)
        self.list_files.currentRowChanged.connect(self._on_file_selected)
        self.btn_apply_rec.clicked.connect(self._on_apply_recommended)

        self.rb_out_same.toggled.connect(self._on_output_mode_changed)
        self.btn_browse_out.clicked.connect(self._on_browse_out)
        self.edit_suffix.textEdited.connect(self._on_suffix_edited)
        self.btn_reset_suffix.clicked.connect(self._on_reset_suffix)

        self.combo_frames.currentIndexChanged.connect(self._refresh_preview)
        self.btn_prev_frame.clicked.connect(lambda: self._step_frame(-1))
        self.btn_next_frame.clicked.connect(lambda: self._step_frame(1))
        self.combo_bg.currentIndexChanged.connect(self._on_bg_changed)

        self.mode_group.idClicked.connect(self._on_mode_changed)

        # HDR10 / DV output spec & calibration presets
        self.chk_out_hdr10.toggled.connect(self._on_spec_toggled)
        self.chk_out_dv.toggled.connect(self._on_spec_toggled)
        self.combo_preview_spec.currentIndexChanged.connect(self._refresh_preview)
        self.combo_hdr_preset.currentIndexChanged.connect(self._on_hdr_preset_changed)
        self.combo_dv_preset.currentIndexChanged.connect(self._on_dv_preset_changed)

        # Linked SDR -> HDR sliders
        self.slider_peak.valueChanged.connect(self._on_peak_changed)
        self.spin_peak.valueChanged.connect(self._on_peak_changed)
        self.slider_dlg.valueChanged.connect(self._on_dlg_changed)
        self.spin_dlg.valueChanged.connect(self._on_dlg_changed)
        self.spin_sat.valueChanged.connect(self._on_params_changed)
        self.spin_mid.valueChanged.connect(self._on_params_changed)
        self.combo_in_gamma.currentIndexChanged.connect(self._on_params_changed)
        self.combo_in_matrix.currentIndexChanged.connect(self._on_params_changed)
        self.chk_to_bt2020.toggled.connect(self._on_params_changed)

        # DV secondary calibration spinboxes
        self.spin_dv_nits.valueChanged.connect(self._on_dv_params_changed)
        self.spin_dv_sat.valueChanged.connect(self._on_dv_params_changed)
        self.spin_dv_mid.valueChanged.connect(self._on_dv_params_changed)

        # Linked HDR adjust sliders
        self.slider_gain.valueChanged.connect(lambda v: self._on_gain_changed(v / 100.0))
        self.spin_gain.valueChanged.connect(self._on_gain_changed)
        self.slider_hdlg.valueChanged.connect(self._on_hdlg_changed)
        self.spin_hdlg.valueChanged.connect(self._on_hdlg_changed)

        # HDR -> SDR sliders
        self.slider_sdr_ref.valueChanged.connect(self._on_sdr_ref_changed)
        self.spin_sdr_ref.valueChanged.connect(self._on_sdr_ref_changed)
        self.combo_out_gamma.currentIndexChanged.connect(self._on_params_changed)
        self.chk_to_bt709.toggled.connect(self._on_params_changed)

        # Shared checkboxes across all 3 mode panels & advanced panel toggle
        self.chk_pure_white.toggled.connect(self._on_pure_white_toggled)
        self.chk_fix_timing.toggled.connect(self._on_fix_timing_toggled)
        self.btn_toggle_adv.toggled.connect(self._on_toggle_advanced)

        self.btn_convert.clicked.connect(self._on_start_convert)
        self.btn_open_out.clicked.connect(self._on_open_out)

    # ------------------------------------------------------------------ Drag & Drop
    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        paths: List[str] = []
        for url in event.mimeData().urls():
            p = url.toLocalFile()
            if os.path.isdir(p):
                for entry in sorted(os.listdir(p)):
                    fp = os.path.join(p, entry)
                    if os.path.isfile(fp) and fp.lower().endswith(".sup"):
                        paths.append(fp)
            elif os.path.isfile(p) and p.lower().endswith(".sup"):
                paths.append(p)
        if paths:
            self.add_sup_files(paths)

    # ------------------------------------------------------------------ File list
    def add_sup_files(self, paths: List[str]) -> None:
        added_first = None
        for p in paths:
            ap = os.path.normpath(p)
            if ap in self._files or not os.path.isfile(ap):
                continue
            self._files.append(ap)
            sz_mb = os.path.getsize(ap) / (1024 * 1024)
            item = QListWidgetItem(f"{os.path.basename(ap)}  ({sz_mb:.1f} MB)")
            item.setToolTip(ap)
            self.list_files.addItem(item)
            if added_first is None:
                added_first = len(self._files) - 1
        self.btn_convert.setEnabled(bool(self._files))
        if added_first is not None and self.list_files.currentRow() < 0:
            self.list_files.setCurrentRow(added_first)

    def _on_add_files(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self, "选择蓝光 PGS (.sup) 字幕文件", "", "PGS 字幕 (*.sup)"
        )
        if files:
            self.add_sup_files(files)

    def _on_add_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "选择包含 .sup 字幕的文件夹")
        if not folder:
            return
        sups = [
            os.path.join(folder, f)
            for f in sorted(os.listdir(folder))
            if f.lower().endswith(".sup") and os.path.isfile(os.path.join(folder, f))
        ]
        if not sups:
            QMessageBox.information(self, "未找到字幕", "该文件夹下没有 .sup 文件。")
            return
        self.add_sup_files(sups)

    def _on_remove_selected(self) -> None:
        row = self.list_files.currentRow()
        if row < 0:
            return
        path = self._files.pop(row)
        self._analyses.pop(path, None)
        self.list_files.takeItem(row)
        self.btn_convert.setEnabled(bool(self._files))
        if not self._files:
            self._current_analysis = None
            self.lbl_diag_res.setText("分辨率：—    总帧数：—    调色板：—")
            self.lbl_diag_y.setText("最高亮度 Y：—    正文主亮度 Y：—")
            self.lbl_diag_timing.setText("帧时序：—")
            self.lbl_diag_timing.setStyleSheet("color: #9CA3AF; font-size: 8.5pt;")
            self.lbl_diag_msg.setText("请先添加或拖入一个 .sup 字幕文件。")
            self.btn_apply_rec.setEnabled(False)
            self.combo_frames.clear()
            self.lbl_orig_img.setPixmap(QPixmap())
            self.lbl_new_img.setPixmap(QPixmap())
            self.lbl_orig_img.setText("添加 .sup 后自动显示字幕画面")
            self.lbl_new_img.setText("调整下方滑块可实时对比亮度变化")

    def _on_clear_files(self) -> None:
        self._files.clear()
        self._analyses.clear()
        self.list_files.clear()
        self._current_analysis = None
        self.btn_convert.setEnabled(False)
        self.btn_apply_rec.setEnabled(False)
        self.combo_frames.clear()
        self.lbl_diag_res.setText("分辨率：—    总帧数：—    调色板：—")
        self.lbl_diag_y.setText("最高亮度 Y：—    正文主亮度 Y：—")
        self.lbl_diag_timing.setText("帧时序：—")
        self.lbl_diag_timing.setStyleSheet("color: #9CA3AF; font-size: 8.5pt;")
        self.lbl_diag_msg.setText("请先添加或拖入一个 .sup 字幕文件。")
        self.lbl_orig_img.setPixmap(QPixmap())
        self.lbl_new_img.setPixmap(QPixmap())
        self.lbl_orig_img.setText("添加 .sup 后自动显示字幕画面")
        self.lbl_new_img.setText("调整下方滑块可实时对比亮度变化")

    def _on_file_selected(self, row: int) -> None:
        if row < 0 or row >= len(self._files):
            return
        path = self._files[row]
        if path in self._analyses:
            self._show_analysis(self._analyses[path])
            return
        self.lbl_status.setText(f"正在分析 {os.path.basename(path)} ...")
        self.lbl_diag_msg.setText("正在解析字幕调色板与抽样预览帧，请稍候...")
        self.btn_apply_rec.setEnabled(False)
        if self._analyze_worker and self._analyze_worker.isRunning():
            self._analyze_worker.wait()
        self._analyze_worker = AnalyzeWorker(path)
        self._analyze_worker.finished_ok.connect(self._on_analysis_done)
        self._analyze_worker.failed.connect(self._on_analysis_failed)
        self._analyze_worker.start()

    def _on_analysis_done(self, path: str, analysis: core.SupAnalysis) -> None:
        self._analyses[path] = analysis
        row = self.list_files.currentRow()
        if 0 <= row < len(self._files) and self._files[row] == path:
            self._show_analysis(analysis)
        self.lbl_status.setText("分析完成")

    def _on_analysis_failed(self, path: str, err: str) -> None:
        self.lbl_status.setText("分析失败")
        self.lbl_diag_msg.setText(f"解析失败：{err}")

    def _show_analysis(self, a: core.SupAnalysis) -> None:
        self._current_analysis = a
        w, h = a.resolution
        self.lbl_diag_res.setText(f"分辨率：{w}×{h}    总帧数：{a.pcs_count}    调色板：{a.pds_count}")
        if a.is_likely_hdr:
            typ_n = core.y_to_hdr_nits(a.typical_y)
            max_n = core.y_to_hdr_nits(a.max_y_overall)
            share_txt = f" (面积 {a.white_share * 100:.0f}%)" if a.white_share > 0 else ""
            self.lbl_diag_y.setText(
                f"最高 Y={a.max_y_overall} ({max_n:.0f}nit)   正文 Y={a.typical_y} ({typ_n:.0f}nit){share_txt}"
            )
        else:
            share_txt = f" (像素面积 {a.white_share * 100:.0f}%)" if a.white_share > 0 else ""
            self.lbl_diag_y.setText(
                f"最高亮度 Y={a.max_y_overall}    正文主亮度 Y={a.typical_y}{share_txt}"
            )
        self.lbl_diag_timing.setText(f"帧时序：{a.timing_summary}")
        if a.recommend_fix_timing:
            self.lbl_diag_timing.setStyleSheet("color: #F87171; font-size: 8.5pt; font-weight: bold;")
        else:
            self.lbl_diag_timing.setStyleSheet("color: #34D399; font-size: 8.5pt;")
        self.lbl_diag_msg.setText(a.diagnosis)
        self.btn_apply_rec.setEnabled(True)

        # Populate sample frames dropdown
        self.combo_frames.blockSignals(True)
        self.combo_frames.clear()
        for sf in a.sample_frames:
            ts = core.format_timestamp(sf.pts_sec)
            self.combo_frames.addItem(f"{ts} · {sf.label} (Y={sf.main_y})")
        self.combo_frames.blockSignals(False)
        if a.sample_frames:
            self.combo_frames.setCurrentIndex(0)

        # Keep linked target dialogue readouts synced to this file's typical_y
        self._sync_dlg_from_peak()
        self._sync_hdlg_from_gain()
        self._refresh_preview()

    def _on_apply_recommended(self) -> None:
        a = self._current_analysis
        if not a:
            return
        if a.recommended_mode == "hdr_adjust":
            self.rb_mode_hadj.setChecked(True)
            self.stack_params.setCurrentIndex(1)
            self._set_gain(a.recommended_hdr_gain)
        else:
            self.rb_mode_s2h.setChecked(True)
            self.stack_params.setCurrentIndex(0)
            self._set_peak(int(round(a.recommended_peak_nits)))
        self.chk_fix_timing.blockSignals(True)
        self.chk_fix_timing.setChecked(a.recommend_fix_timing)
        self.chk_fix_timing.blockSignals(False)
        self._update_adv_panel_visibility()
        self._update_adv_toggle_label()
        self._update_suffix_auto()
        self._refresh_preview()

    # ------------------------------------------------------------------ Parameters
    def _current_mode(self) -> str:
        idx = self.stack_params.currentIndex()
        if idx == 0:
            return "sdr_to_hdr"
        if idx == 1:
            return "hdr_adjust"
        return "hdr_to_sdr"

    def _effective_in_gamma(self) -> float:
        return float(self.combo_in_gamma.currentData() or 2.4) * float(self.spin_mid.value())

    def _typical_sdr_y(self) -> int:
        if self._current_analysis and not self._current_analysis.is_likely_hdr:
            return self._current_analysis.typical_y
        return 157

    def _build_dv_config(self) -> core.ConvertConfig:
        base_g = float(self.combo_in_gamma.currentData() or 2.4)
        dv_mid = float(self.spin_dv_mid.value())
        dv_nits = float(self.spin_dv_nits.value())
        dv_peak = core.peak_for_target_dialogue(self._typical_sdr_y(), dv_nits, base_g * dv_mid)
        return core.ConvertConfig(
            mode="sdr_to_hdr",
            peak_nits=dv_peak,
            input_gamma=base_g,
            input_matrix=str(self.combo_in_matrix.currentData() or "bt709"),
            convert_to_bt2020=self.chk_to_bt2020.isChecked(),
            neutral_snap_tol=5 if self.chk_pure_white.isChecked() else 0,
            fix_frame_timing=self.chk_fix_timing.isChecked(),
            timing_pad_ms=1.0,
            saturation_boost=float(self.spin_dv_sat.value()),
            midtone_gamma_scale=dv_mid,
            output_tag="DV",
        )

    def _build_config(self) -> core.ConvertConfig:
        mode = self._current_mode()
        dual_active = mode == "sdr_to_hdr" and self.chk_out_hdr10.isChecked() and self.chk_out_dv.isChecked()
        only_dv = mode == "sdr_to_hdr" and not self.chk_out_hdr10.isChecked() and self.chk_out_dv.isChecked()
        tag = "HDR10" if (dual_active or (mode == "sdr_to_hdr" and self.chk_out_hdr10.isChecked())) else ""
        if only_dv:
            return self._build_dv_config()
        return core.ConvertConfig(
            mode=mode,
            peak_nits=float(self.spin_peak.value()),
            input_gamma=float(self.combo_in_gamma.currentData() or 2.4),
            input_matrix=str(self.combo_in_matrix.currentData() or "bt709"),
            convert_to_bt2020=self.chk_to_bt2020.isChecked(),
            hdr_gain=float(self.spin_gain.value()),
            sdr_ref_nits=float(self.spin_sdr_ref.value()),
            output_gamma=float(self.combo_out_gamma.currentData() or 2.4),
            convert_to_bt709=self.chk_to_bt709.isChecked(),
            neutral_snap_tol=5 if self.chk_pure_white.isChecked() else 0,
            fix_frame_timing=self.chk_fix_timing.isChecked(),
            timing_pad_ms=1.0,
            saturation_boost=float(self.spin_sat.value()) if mode == "sdr_to_hdr" else 1.0,
            midtone_gamma_scale=float(self.spin_mid.value()) if mode == "sdr_to_hdr" else 1.0,
            output_tag=tag,
        )

    def _on_spec_toggled(self) -> None:
        h = self.chk_out_hdr10.isChecked()
        d = self.chk_out_dv.isChecked()
        if not h and not d:
            # Keep at least one checked
            sender = self.sender()
            if sender is self.chk_out_dv:
                self.chk_out_hdr10.setChecked(True)
                h = True
            else:
                self.chk_out_dv.setChecked(True)
                d = True
        dual = h and d
        self.lbl_dual_badge.setVisible(dual)
        self.widget_dv_row.setVisible(d)
        self.combo_preview_spec.setEnabled(dual)
        if not dual:
            self.combo_preview_spec.blockSignals(True)
            self.combo_preview_spec.setCurrentIndex(1 if d else 0)
            self.combo_preview_spec.blockSignals(False)
        self._update_adv_toggle_label()
        self._update_suffix_auto()
        self._refresh_swatches()
        self._refresh_preview()

    def _on_hdr_preset_changed(self, _idx: int) -> None:
        data = self.combo_hdr_preset.currentData()
        if not data:
            return
        val, sat, mid, kind = data
        self._updating_links = True
        self.spin_sat.setValue(sat)
        self.spin_mid.setValue(mid)
        self._updating_links = False
        self._update_adv_toggle_label()
        if kind == "peak":
            self._set_peak(int(round(val)))
        else:
            self._set_target_dialogue(int(round(val)))

    def _on_dv_preset_changed(self, _idx: int) -> None:
        data = self.combo_dv_preset.currentData()
        if not data:
            return
        nits, sat, mid = data
        self._updating_links = True
        self.spin_dv_nits.setValue(int(nits))
        self.spin_dv_sat.setValue(float(sat))
        self.spin_dv_mid.setValue(float(mid))
        self._updating_links = False
        self._update_adv_toggle_label()
        self._refresh_swatches()
        self._refresh_preview()

    def _on_dv_params_changed(self) -> None:
        if self._updating_links:
            return
        self._update_adv_toggle_label()
        self._update_suffix_auto()
        self._refresh_swatches()
        self._refresh_preview()

    def _on_mode_changed(self, idx: int) -> None:
        self.stack_params.setCurrentIndex(idx)
        self._update_adv_panel_visibility()
        self._update_adv_toggle_label()
        self._update_suffix_auto()
        self._refresh_swatches()
        self._refresh_preview()

    def _on_toggle_advanced(self, expanded: bool) -> None:
        self.panel_advanced.setVisible(expanded)
        self._update_adv_panel_visibility()
        self._update_adv_toggle_label()

    def _update_adv_panel_visibility(self) -> None:
        mode = self._current_mode()
        self.adv_s2h_wrap.setVisible(mode == "sdr_to_hdr")
        self.adv_h2s_wrap.setVisible(mode == "hdr_to_sdr")
        self._refresh_swatches()

    def _has_custom_advanced_settings(self) -> bool:
        mode = self._current_mode()
        if mode == "sdr_to_hdr":
            if self.chk_out_dv.isChecked() or not self.chk_out_hdr10.isChecked():
                return True
            if abs(float(self.spin_sat.value()) - 1.0) > 1e-3:
                return True
            if abs(float(self.spin_mid.value()) - 1.0) > 1e-3:
                return True
            if abs(float(self.combo_in_gamma.currentData() or 2.4) - 2.4) > 1e-3:
                return True
            if str(self.combo_in_matrix.currentData() or "bt709") != "bt709":
                return True
            if not self.chk_to_bt2020.isChecked():
                return True
        elif mode == "hdr_to_sdr":
            if abs(float(self.combo_out_gamma.currentData() or 2.4) - 2.4) > 1e-3:
                return True
            if not self.chk_to_bt709.isChecked():
                return True
        return False

    def _update_adv_toggle_label(self) -> None:
        if self.btn_toggle_adv.isChecked():
            self.btn_toggle_adv.setText("收起高级 ▲")
        elif self._has_custom_advanced_settings():
            self.btn_toggle_adv.setText("高级调色 (已定制) ▼")
        else:
            self.btn_toggle_adv.setText("高级调色 ▼")

    def _on_pure_white_toggled(self, checked: bool) -> None:
        self._update_suffix_auto()
        self._refresh_swatches()
        self._refresh_preview()

    def _on_fix_timing_toggled(self, checked: bool) -> None:
        self._update_suffix_auto()

    def _set_peak(self, peak: int) -> None:
        peak = max(100, min(1500, int(peak)))
        self._updating_links = True
        self.slider_peak.setValue(peak)
        self.spin_peak.setValue(peak)
        self._updating_links = False
        self._sync_dlg_from_peak()
        self._update_suffix_auto()
        self._refresh_swatches()
        self._refresh_preview()

    def _set_target_dialogue(self, target_nits: int) -> None:
        self._on_dlg_changed(max(80, min(400, int(target_nits))))

    def _on_peak_changed(self, value: int) -> None:
        if self._updating_links:
            return
        self._updating_links = True
        self.slider_peak.setValue(value)
        self.spin_peak.setValue(value)
        self._updating_links = False
        self._sync_dlg_from_peak()
        self._update_suffix_auto()
        self._refresh_swatches()
        self._refresh_preview()

    def _sync_dlg_from_peak(self) -> None:
        typical_y = self._typical_sdr_y()
        gamma = self._effective_in_gamma()
        dlg = int(round(core.target_dialogue_for_peak(typical_y, float(self.spin_peak.value()), gamma)))
        dlg = max(80, min(400, dlg))
        self._updating_links = True
        self.slider_dlg.setValue(dlg)
        self.spin_dlg.setValue(dlg)
        self._updating_links = False

    def _on_dlg_changed(self, target_nits: int) -> None:
        if self._updating_links:
            return
        typical_y = self._typical_sdr_y()
        gamma = self._effective_in_gamma()
        peak = int(round(core.peak_for_target_dialogue(typical_y, float(target_nits), gamma)))
        peak = max(100, min(1500, peak))
        self._updating_links = True
        self.slider_dlg.setValue(target_nits)
        self.spin_dlg.setValue(target_nits)
        self.slider_peak.setValue(peak)
        self.spin_peak.setValue(peak)
        self._updating_links = False
        self._update_suffix_auto()
        self._refresh_swatches()
        self._refresh_preview()

    def _set_gain(self, gain: float) -> None:
        gain = max(0.30, min(4.00, round(gain, 2)))
        self._updating_links = True
        self.slider_gain.setValue(int(round(gain * 100)))
        self.spin_gain.setValue(gain)
        self._updating_links = False
        self._sync_hdlg_from_gain()
        self._update_suffix_auto()
        self._refresh_preview()

    def _on_gain_changed(self, gain: float) -> None:
        if self._updating_links:
            return
        gain = max(0.30, min(4.00, float(gain)))
        self._updating_links = True
        self.slider_gain.setValue(int(round(gain * 100)))
        self.spin_gain.setValue(gain)
        self._updating_links = False
        self._sync_hdlg_from_gain()
        self._update_suffix_auto()
        self._refresh_preview()

    def _sync_hdlg_from_gain(self) -> None:
        typ_y = self._current_analysis.typical_y if self._current_analysis else 119
        base_nits = core.y_to_hdr_nits(typ_y) if (self._current_analysis and self._current_analysis.is_likely_hdr) else 68.3
        out_nits = int(round(max(80.0, min(400.0, base_nits * self.spin_gain.value()))))
        self._updating_links = True
        self.slider_hdlg.setValue(out_nits)
        self.spin_hdlg.setValue(out_nits)
        self._updating_links = False

    def _on_hdlg_changed(self, target_nits: int) -> None:
        if self._updating_links:
            return
        typ_y = self._current_analysis.typical_y if self._current_analysis else 119
        base_nits = core.y_to_hdr_nits(typ_y) if (self._current_analysis and self._current_analysis.is_likely_hdr) else 68.3
        gain = max(0.30, min(4.00, float(target_nits) / max(10.0, base_nits)))
        self._updating_links = True
        self.slider_hdlg.setValue(target_nits)
        self.spin_hdlg.setValue(target_nits)
        self.slider_gain.setValue(int(round(gain * 100)))
        self.spin_gain.setValue(round(gain, 2))
        self._updating_links = False
        self._update_suffix_auto()
        self._refresh_preview()

    def _on_sdr_ref_changed(self, val: int) -> None:
        if self._updating_links:
            return
        self._updating_links = True
        self.slider_sdr_ref.setValue(val)
        self.spin_sdr_ref.setValue(val)
        self._updating_links = False
        self._update_suffix_auto()
        self._refresh_preview()

    def _on_params_changed(self) -> None:
        if self._updating_links:
            return
        self._sync_dlg_from_peak()
        self._update_adv_toggle_label()
        self._update_suffix_auto()
        self._refresh_swatches()
        self._refresh_preview()

    def _refresh_swatches(self) -> None:
        mode = self._current_mode()
        typ_y = self._typical_sdr_y() if mode == "sdr_to_hdr" else 235
        if mode == "sdr_to_hdr":
            show_h = self.chk_out_hdr10.isChecked()
            show_d = self.chk_out_dv.isChecked()
            self.swatch_hdr.setVisible(show_h)
            self.swatch_dv.setVisible(show_d)
            if show_h:
                sw, pq, yv = core.compute_calibration_swatches(self._build_config() if not (show_d and not show_h) else self._build_hdr10_config(), typ_y)
                self.swatch_hdr.set_data("HDR10", sw, pq, yv)
            if show_d:
                sw, pq, yv = core.compute_calibration_swatches(self._build_dv_config(), typ_y)
                self.swatch_dv.set_data("DV", sw, pq, yv)
        elif mode == "hdr_adjust":
            self.swatch_hdr.setVisible(True)
            self.swatch_dv.setVisible(False)
            sw, pq, yv = core.compute_calibration_swatches(self._build_config(), 235)
            self.swatch_hdr.set_data("HDR", sw, pq, yv)
        else:
            self.swatch_hdr.setVisible(False)
            self.swatch_dv.setVisible(False)

    def _build_hdr10_config(self) -> core.ConvertConfig:
        return core.ConvertConfig(
            mode="sdr_to_hdr",
            peak_nits=float(self.spin_peak.value()),
            input_gamma=float(self.combo_in_gamma.currentData() or 2.4),
            input_matrix=str(self.combo_in_matrix.currentData() or "bt709"),
            convert_to_bt2020=self.chk_to_bt2020.isChecked(),
            neutral_snap_tol=5 if self.chk_pure_white.isChecked() else 0,
            fix_frame_timing=self.chk_fix_timing.isChecked(),
            timing_pad_ms=1.0,
            saturation_boost=float(self.spin_sat.value()),
            midtone_gamma_scale=float(self.spin_mid.value()),
            output_tag="HDR10",
        )

    # ------------------------------------------------------------------ Output
    def _on_output_mode_changed(self) -> None:
        custom = self.rb_out_custom.isChecked()
        self.edit_out_dir.setEnabled(custom)
        self.btn_browse_out.setEnabled(custom)

    def _on_browse_out(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "选择输出文件夹")
        if folder:
            self.edit_out_dir.setText(folder)

    def _on_suffix_edited(self) -> None:
        self._suffix_user_edited = True

    def _on_reset_suffix(self) -> None:
        self._suffix_user_edited = False
        self._update_suffix_auto()

    def _update_suffix_auto(self) -> None:
        if self._suffix_user_edited:
            return
        self.edit_suffix.blockSignals(True)
        self.edit_suffix.setText(core.suggest_suffix(self._build_config()))
        self.edit_suffix.blockSignals(False)

    # ------------------------------------------------------------------ Preview
    def _on_bg_changed(self) -> None:
        bg = str(self.combo_bg.currentData() or "#08090C")
        style = f"QFrame#previewBox {{ background-color: {bg}; border: 1px solid #30343F; border-radius: 6px; }}"
        self.box_orig.setStyleSheet(style)
        self.box_new.setStyleSheet(style)

    def _step_frame(self, delta: int) -> None:
        cnt = self.combo_frames.count()
        if cnt <= 0:
            return
        idx = (self.combo_frames.currentIndex() + delta) % cnt
        self.combo_frames.setCurrentIndex(idx)

    def _rgba_to_pixmap(self, rgba: bytes, w: int, h: int, target_lbl: QLabel) -> QPixmap:
        img = QImage(rgba, w, h, w * 4, QImage.Format.Format_RGBA8888).copy()
        pm = QPixmap.fromImage(img)
        max_w = max(280, target_lbl.width() - 8)
        max_h = max(170, target_lbl.height() - 8)
        return pm.scaled(max_w, max_h, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)

    def _refresh_preview(self) -> None:
        a = self._current_analysis
        if not a or not a.sample_frames:
            return
        idx = self.combo_frames.currentIndex()
        if idx < 0 or idx >= len(a.sample_frames):
            return
        sf = a.sample_frames[idx]
        cfg = self._build_config()

        # Render Original
        orig_rgba, orig_main, orig_max = core.render_sample_rgba(
            sf,
            palette_override=sf.palette,
            interpret_as_hdr=a.is_likely_hdr,
            preview_white_nits=203.0,
        )
        self.lbl_orig_img.setPixmap(self._rgba_to_pixmap(orig_rgba, sf.crop_w, sf.crop_h, self.lbl_orig_img))
        if a.is_likely_hdr:
            btxt, bcol = _rating_badge(orig_main)
            self.lbl_orig_title.setText("原字幕（按 HDR PQ 解读）")
            self.lbl_orig_info.setText(
                f"主亮度 <b style='color:{bcol}'>{btxt}</b> · 最高 <b>{orig_max:.0f} nits</b>"
            )
        else:
            self.lbl_orig_title.setText("原字幕（按 SDR BT.709 解读）")
            self.lbl_orig_info.setText(
                f"主亮度 <b>Y={orig_main:.0f}</b> · 最高 <b>Y={orig_max:.0f}</b>"
            )

        # Render Converted (uses active preview spec in SDR->HDR dual mode)
        self._refresh_swatches()
        if self._current_mode() == "sdr_to_hdr" and self.chk_out_dv.isChecked() and self.combo_preview_spec.currentData() == "dv":
            preview_cfg = self._build_dv_config()
            spec_label = "DV PQ 模拟"
        elif self._current_mode() == "sdr_to_hdr":
            preview_cfg = self._build_hdr10_config()
            spec_label = "HDR10 PQ 模拟"
        else:
            preview_cfg = cfg
            spec_label = "HDR PQ 模拟"

        conv_pal = core.convert_palette(sf.palette, preview_cfg)
        out_hdr = core.output_is_hdr(preview_cfg, a.is_likely_hdr)
        new_rgba, new_main, new_max = core.render_sample_rgba(
            sf,
            palette_override=conv_pal,
            interpret_as_hdr=out_hdr,
            preview_white_nits=203.0,
        )
        self.lbl_new_img.setPixmap(self._rgba_to_pixmap(new_rgba, sf.crop_w, sf.crop_h, self.lbl_new_img))
        if out_hdr:
            btxt, bcol = _rating_badge(new_main)
            self.lbl_new_title.setText(f"转换后预览（{spec_label}）")
            self.lbl_new_info.setText(
                f"主亮度 <b style='color:{bcol}'>{btxt}</b> · 最高 <b>{new_max:.0f} nits</b>"
            )
        else:
            self.lbl_new_title.setText("转换后预览（SDR BT.709 模拟）")
            self.lbl_new_info.setText(
                f"主亮度 <b>Y={new_main:.0f}</b> · 最高 <b>Y={new_max:.0f}</b>"
            )

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._current_analysis and self._current_analysis.sample_frames:
            self._refresh_preview()

    # ------------------------------------------------------------------ Convert
    def _on_start_convert(self) -> None:
        if not self._files:
            return
        if self._convert_worker and self._convert_worker.isRunning():
            self._convert_worker.cancel()
            self.lbl_status.setText("正在取消...")
            return

        custom_dir = self.edit_out_dir.text().strip() if self.rb_out_custom.isChecked() else ""
        if self.rb_out_custom.isChecked() and not custom_dir:
            QMessageBox.warning(self, "请选择输出目录", "你选择了自定义输出目录，但还没有指定文件夹。")
            return

        # Build list of (config, auto_suffix) pairs (supports HDR10 + DV dual output)
        mode = self._current_mode()
        cfgs: List[core.ConvertConfig] = []
        if mode == "sdr_to_hdr":
            if self.chk_out_hdr10.isChecked():
                cfgs.append(self._build_hdr10_config())
            if self.chk_out_dv.isChecked():
                cfgs.append(self._build_dv_config())
        else:
            cfgs.append(self._build_config())

        jobs: List[tuple[str, str, core.ConvertConfig]] = []
        user_suffix = self.edit_suffix.text().strip()
        for src in self._files:
            stem, ext = os.path.splitext(os.path.basename(src))
            out_dir = custom_dir if custom_dir else os.path.dirname(src)
            for cfg in cfgs:
                sfx = user_suffix if (len(cfgs) == 1 and self._suffix_user_edited and user_suffix) else core.suggest_suffix(cfg)
                dst = os.path.join(out_dir, f"{stem}{sfx}{ext}")
                if os.path.normcase(os.path.abspath(src)) == os.path.normcase(os.path.abspath(dst)):
                    dst = os.path.join(out_dir, f"{stem}{sfx}_new{ext}")
                jobs.append((src, dst, cfg))

        self._last_output_dir = os.path.dirname(jobs[0][1])

        self.progress.setValue(0)
        self.btn_convert.setText("取消转换")
        self.btn_open_out.setEnabled(False)
        self._convert_worker = ConvertWorker(jobs)
        self._convert_worker.progress.connect(self._on_convert_progress)
        self._convert_worker.finished_all.connect(self._on_convert_finished)
        self._convert_worker.start()

    def _on_convert_progress(self, pct: int, text: str) -> None:
        self.progress.setValue(pct)
        self.lbl_status.setText(text)

    def _on_convert_finished(self, successes: list, errors: list) -> None:
        self.btn_convert.setText("开始批量转换")
        self.progress.setValue(100 if not errors and successes else self.progress.value())
        if successes:
            self.btn_open_out.setEnabled(True)
        total_sec = sum(r.get("elapsed", 0.0) for r in successes)
        if errors:
            err_lines = "\n".join(f"- {os.path.basename(p)}: {m}" for p, m in errors[:5])
            self.lbl_status.setText(f"完成 {len(successes)} 个，失败 {len(errors)} 个")
            QMessageBox.warning(self, "部分文件转换失败", f"成功 {len(successes)} 个，失败 {len(errors)} 个：\n\n{err_lines}")
        elif successes:
            self.lbl_status.setText(f"全部完成！共 {len(successes)} 个，耗时 {total_sec:.1f}s")
            out_names = "\n".join(f"• {os.path.basename(r['dst_path'])}" for r in successes[:6])
            more = f"\n…等共 {len(successes)} 个文件" if len(successes) > 6 else ""
            QMessageBox.information(
                self,
                "转换完成",
                f"已成功无损转换 {len(successes)} 个字幕文件（总耗时 {total_sec:.1f} 秒）：\n\n{out_names}{more}",
            )
        else:
            self.lbl_status.setText("已取消")

    def _on_open_out(self) -> None:
        if self._last_output_dir and os.path.isdir(self._last_output_dir):
            os.startfile(self._last_output_dir)


def main() -> int:
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor("#181A1F"))
    pal.setColor(QPalette.ColorRole.WindowText, QColor("#E5E7EB"))
    pal.setColor(QPalette.ColorRole.Base, QColor("#15171C"))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor("#22252C"))
    pal.setColor(QPalette.ColorRole.Text, QColor("#F3F4F6"))
    pal.setColor(QPalette.ColorRole.Button, QColor("#262B36"))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor("#E5E7EB"))
    pal.setColor(QPalette.ColorRole.Highlight, QColor("#2563EB"))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#FFFFFF"))
    app.setPalette(pal)
    # Explicitly load Microsoft YaHei in offscreen screenshot mode so CJK renders cleanly
    if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
        font_path = r"C:\Windows\Fonts\msyh.ttc"
        if os.path.isfile(font_path):
            fid = QFontDatabase.addApplicationFont(font_path)
            if fid >= 0:
                fams = QFontDatabase.applicationFontFamilies(fid)
                if fams:
                    app.setFont(QFont(fams[0], 9))
    else:
        app.setFont(QFont("Microsoft YaHei UI", 9))

    app.setStyleSheet(DARK_STYLESHEET)

    args = sys.argv[1:]
    icon_path = _resource_path(os.path.join("assets", "app.ico"))
    app_icon = QIcon(icon_path) if os.path.isfile(icon_path) else QIcon()
    if not app_icon.isNull():
        app.setWindowIcon(app_icon)

    win = MainWindow()
    if not app_icon.isNull():
        win.setWindowIcon(app_icon)

    if "--smoke-test" in args:
        win.show()
        app.processEvents()
        win.close()
        return 0

    if "--verify-screenshot" in args:
        idx = args.index("--verify-screenshot")
        sup_path = args[idx + 1]
        out_png = args[idx + 2]
        win.show()
        win.add_sup_files([sup_path])
        # Run synchronous analysis so screenshot captures populated preview immediately
        analysis = core.analyze_sup_file(sup_path, max_samples=10)
        win._analyses[os.path.normpath(sup_path)] = analysis
        win._show_analysis(analysis)
        # Pick first representative frame and apply recommended settings
        win._on_apply_recommended()
        if "--expand-adv" in args:
            win.btn_toggle_adv.setChecked(True)
            win.chk_out_dv.setChecked(True)
        win._refresh_swatches()
        win._refresh_preview()
        for _ in range(10):
            app.processEvents()
        win.grab().save(out_png, "PNG")
        return 0

    # Open any .sup files passed via CLI / drag onto exe
    cli_sups = [p for p in args if os.path.isfile(p) and p.lower().endswith(".sup")]
    win.show()
    if cli_sups:
        win.add_sup_files(cli_sups)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
