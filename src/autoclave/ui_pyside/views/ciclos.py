import socket
from datetime import datetime

from PySide6.QtCore import QDate, QMarginsF, QSizeF, Qt
from PySide6.QtGui import QFont, QPainter, QPageLayout, QPageSize
from PySide6.QtPrintSupport import QPrinter
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QMessageBox,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import (
    BodyLabel,
    CalendarPicker,
    CheckBox,
    PrimaryPushButton,
    PushButton,
    SubtitleLabel,
    TableWidget,
)

from autoclave.devices.printer.win32_printer import PRINTER_NAME, print_raw
from autoclave.services.domain.logging import ticket_formatter as _tf

_PAPER_W_MM   = 55.0
_MARGIN_H_MM  = 2.0
_MARGIN_V_MM  = 3.0
_CHARS_LINE   = 30      # max chars per line at 55 mm
_FONT_PT      = 7
_FONT_FAMILY  = "Courier New"


# ── Construcción de líneas de un ciclo ────────────────────────────────────────

def _build_cycle_lines(ciclo: dict, lecturas: list) -> list[str]:
    """Arma el ticket de un ciclo guardado con el mismo formato que la
    reimpresión del backend (ticket_formatter.format_ticket), para que las dos
    salidas sean idénticas. TIR (2-dic): antes armaba encabezado, filas y pie
    por su cuenta (sin carga, F0, líneas del resultado ni la tabla de las
    entradas mostradas). Texto sin bytes de control (TIR-08)."""
    return _tf.format_ticket(ciclo, lecturas).split("\n")


def _wrap(text: str, max_chars: int) -> list[str]:
    if len(text) <= max_chars:
        return [text]
    return [text[i:i + max_chars] for i in range(0, len(text), max_chars)]


# COR (3-dic): el envío por correo de AutoclaveSettings (SMTP con una cuenta
# propia) se retiró; el correo de ciclos sale solo por Brevo desde la
# pantalla principal (Historial y Reportes). DECISIÓN PENDIENTE de Cristian
# Cubides (DEP-01): adaptar este botón al envío por Brevo o retirarlo.


class CiclosView(QWidget):
    def __init__(self, nav_callback):
        super().__init__()
        self._nav = nav_callback
        from autoclave.services.domain.logging.db_manager import DbManager as _DbManager
        self._db = _DbManager()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)

        # Cabecera
        header_row = QHBoxLayout()
        btn_back = PushButton("← Volver")
        btn_back.clicked.connect(lambda: self._nav("impresion_menu"))
        header_row.addWidget(btn_back)
        header_row.addStretch()
        layout.addLayout(header_row)

        layout.addWidget(SubtitleLabel("Historial de Ciclos"))

        # Filtro de fecha
        filter_row = QHBoxLayout()
        filter_row.addWidget(BodyLabel("Desde:"))
        self._desde = CalendarPicker()
        self._desde.setDate(QDate.currentDate().addDays(-30))
        filter_row.addWidget(self._desde)

        filter_row.addWidget(BodyLabel("Hasta:"))
        self._hasta = CalendarPicker()
        self._hasta.setDate(QDate.currentDate())
        filter_row.addWidget(self._hasta)

        btn_filter = PushButton("Filtrar")
        btn_filter.clicked.connect(self._load_data)
        filter_row.addWidget(btn_filter)
        filter_row.addStretch()

        self._chk_all = CheckBox("Seleccionar todos")
        self._chk_all.stateChanged.connect(self._toggle_all)
        filter_row.addWidget(self._chk_all)
        layout.addLayout(filter_row)

        # Tabla
        self._table = TableWidget()
        self._table.setColumnCount(6)
        self._table.setHorizontalHeaderLabels(
            ["✓", "#", "Programa", "Fecha inicio", "Duración (min)", "Resultado"]
        )
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self._table.horizontalHeader().setStretchLastSection(True)
        self._table.setColumnWidth(0, 36)
        layout.addWidget(self._table, stretch=1)

        # Botones de acción
        btn_row = QHBoxLayout()
        btn_row.addStretch()

        btn_print = PrimaryPushButton("Imprimir seleccionados")
        btn_print.setFixedWidth(200)
        btn_print.clicked.connect(self._print_selected)
        btn_row.addWidget(btn_print)

        self._btn_email = PushButton("Enviar por correo")
        self._btn_email.setFixedWidth(180)
        self._btn_email.setEnabled(False)
        self._btn_email.clicked.connect(self._email_selected)
        btn_row.addWidget(self._btn_email)

        layout.addLayout(btn_row)

    # ── Lifecycle ─────────────────────────────────────────────────────

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._load_data()
        self._btn_email.setEnabled(self._has_internet())

    # ── Datos ─────────────────────────────────────────────────────────

    def _load_data(self) -> None:
        desde_q = self._desde.getDate()
        hasta_q = self._hasta.getDate()
        desde = desde_q.toString("yyyy-MM-dd") if desde_q.isValid() else None
        hasta = hasta_q.toString("yyyy-MM-dd") if hasta_q.isValid() else None

        rows = self._db.get_ciclos_rango(desde=desde, hasta=hasta, limite=200)

        self._chk_all.blockSignals(True)
        self._chk_all.setChecked(False)
        self._chk_all.blockSignals(False)

        self._table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            inicio = row["fecha_inicio"] or ""
            fin    = row["fecha_fin"] or ""
            try:
                t0 = datetime.fromisoformat(inicio)
                t1 = datetime.fromisoformat(fin)
                dur = str((t1 - t0).seconds // 60)
            except Exception:
                dur = "—"

            chk = QTableWidgetItem()
            chk.setCheckState(Qt.CheckState.Unchecked)
            chk.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            chk.setData(Qt.ItemDataRole.UserRole, row["id"])
            self._table.setItem(i, 0, chk)
            self._table.setItem(i, 1, QTableWidgetItem(str(row["numero_ciclo"])))
            self._table.setItem(i, 2, QTableWidgetItem(row["nombre_ciclo"] or ""))
            self._table.setItem(i, 3, QTableWidgetItem(inicio[:19]))
            self._table.setItem(i, 4, QTableWidgetItem(dur))
            self._table.setItem(i, 5, QTableWidgetItem(row["resultado"] or ""))

    def _toggle_all(self, state: int) -> None:
        cs = (Qt.CheckState.Checked if state == Qt.CheckState.Checked.value
              else Qt.CheckState.Unchecked)
        for r in range(self._table.rowCount()):
            item = self._table.item(r, 0)
            if item:
                item.setCheckState(cs)

    def _get_selected_ids(self) -> list:
        ids = []
        for r in range(self._table.rowCount()):
            item = self._table.item(r, 0)
            if item and item.checkState() == Qt.CheckState.Checked:
                ids.append(item.data(Qt.ItemDataRole.UserRole))
        return ids

    def _load_cycles_data(self, ciclo_ids: list) -> list:
        result = []
        for cid in ciclo_ids:
            ciclo    = self._db.get_ciclo(cid)
            lecturas = self._db.get_lecturas_para_imprimir(cid)
            if ciclo is not None:
                result.append((dict(ciclo), [dict(l) for l in lecturas]))
        return result

    # ── Impresión (QPainter — sin HTML) ──────────────────────────────

    def _print_selected(self) -> None:
        ids = self._get_selected_ids()
        if not ids:
            return
        cycles_data = self._load_cycles_data(ids)
        if not cycles_data:
            return
        text = "\n".join(
            line
            for ciclo, lecturas in cycles_data
            for line in _build_cycle_lines(ciclo, lecturas)
        )
        # TIR-02/08: la interlínea de la tabla solo en lo que va a la impresora
        if not print_raw(_tf.para_impresora(text), PRINTER_NAME):
            QMessageBox.warning(self, "Imprimir", "No se pudo imprimir el ticket.")

    def _draw_cycles(self, printer: QPrinter, cycles_data: list) -> None:
        if not cycles_data:
            return
        painter = QPainter(printer)
        font = QFont(_FONT_FAMILY, _FONT_PT)
        painter.setFont(font)
        fm = painter.fontMetrics()

        page_rect  = printer.pageRect(QPrinter.Unit.DevicePixel)
        char_w     = fm.horizontalAdvance("M")
        chars_line = max(20, int(page_rect.width() // char_w))
        line_h     = fm.lineSpacing() + 1

        for idx, (ciclo, lecturas) in enumerate(cycles_data):
            if idx > 0:
                printer.newPage()
            y = page_rect.top() + fm.ascent()
            for raw in _build_cycle_lines(ciclo, lecturas):
                for seg in _wrap(raw, chars_line):
                    painter.drawText(int(page_rect.left()), int(y), seg)
                    y += line_h

        painter.end()

    # ── PDF por ciclo (para email) ────────────────────────────────────

    def _generate_cycle_pdf(self, ciclo: dict, lecturas: list, path: str) -> None:
        lines    = _build_cycle_lines(ciclo, lecturas)
        n_lines  = sum(len(_wrap(ln, _CHARS_LINE)) for ln in lines)
        h_mm     = max(60.0, n_lines * 3.6 + 10.0)

        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
        printer.setOutputFileName(path)
        printer.setPageSize(
            QPageSize(QSizeF(_PAPER_W_MM, h_mm), QPageSize.Unit.Millimeter)
        )
        printer.setPageMargins(
            QMarginsF(_MARGIN_H_MM, _MARGIN_V_MM, _MARGIN_H_MM, _MARGIN_V_MM),
            QPageLayout.Unit.Millimeter,
        )
        self._draw_cycles(printer, [(ciclo, lecturas)])

    # ── Envío por correo ──────────────────────────────────────────────

    @staticmethod
    def _has_internet() -> bool:
        try:
            socket.create_connection(("8.8.8.8", 53), timeout=2)
            return True
        except OSError:
            return False

    def _email_selected(self) -> None:
        QMessageBox.information(
            self, "Correo",
            "El envío por correo se hace desde la pantalla principal del autoclave "
            "(Historial o Reportes).")

