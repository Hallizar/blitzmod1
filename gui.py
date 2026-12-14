"""Графический редактор BlitzMod Studio.

Запуск: python -m blitzmod gui
Зависимости GUI: pip install -r requirements-gui.txt
"""
from __future__ import annotations

import os
import sys
import struct
import traceback
from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QFileDialog, QTreeWidget, QTreeWidgetItem,
    QTableWidget, QTableWidgetItem, QSplitter, QDockWidget, QMessageBox,
    QLabel, QStatusBar, QToolBar, QInputDialog, QHeaderView, QWidget,
    QVBoxLayout, QHBoxLayout, QPushButton
)

from . import dvpl
from .sc2 import read_scene, write_scene
from .sc2.model import VertexFormat, vertex_stride, describe_vertex_format
from .sc2.keyedarchive import (
    TYPE_BYTE_ARRAY, TYPE_KEYED_ARCHIVE, TYPE_NAMES, Variant,
    TYPE_BOOLEAN, TYPE_INT32, TYPE_UINT32, TYPE_FLOAT, TYPE_STRING,
    TYPE_WIDE_STRING, TYPE_INT64, TYPE_UINT64, TYPE_FLOAT64,
    TYPE_INT8, TYPE_UINT8, TYPE_INT16, TYPE_UINT16,
    TYPE_FASTNAME, TYPE_FILEPATH, TYPE_VECTOR2, TYPE_VECTOR3,
    TYPE_VECTOR4, TYPE_COLOR, TYPE_AABBOX3,
    TYPE_MATRIX2, TYPE_MATRIX3, TYPE_MATRIX4,
)


class Viewport(QWidget):
    """3D viewport. Requires pyqtgraph.opengl; gracefully reports if unavailable."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.gl = None
        self.view = None
        self.mesh_item = None
        layout = QVBoxLayout(self)
        try:
            import pyqtgraph.opengl as gl
            self.gl = gl
            self.view = gl.GLViewWidget()
            self.view.setBackgroundColor((28, 31, 38))
            self.view.opts["distance"] = 8
            self.view.addItem(gl.GLAxisItem())
            grid = gl.GLGridItem()
            grid.setSize(10, 10)
            grid.setSpacing(1, 1)
            self.view.addItem(grid)
            layout.addWidget(self.view)
            self.placeholder = None
        except Exception as exc:
            self.placeholder = QLabel(
                "3D-просмотр недоступен.\n"
                "Установите зависимости из requirements-gui.txt\n\n"
                f"{exc}"
            )
            self.placeholder.setAlignment(Qt.AlignCenter)
            self.placeholder.setWordWrap(True)
            layout.addWidget(self.placeholder)

    def clear(self):
        if self.view and self.mesh_item:
            self.view.removeItem(self.mesh_item)
        self.mesh_item = None

    def show_polygon_group(self, archive):
        self.clear()
        if not self.view:
            return
        try:
            fmt = int(archive.get("vertexFormat", 0))
            count = int(archive.get("vertexCount", 0))
            index_count = int(archive.get("indexCount", 0))
            raw = archive.get("vertices", b"")
            indices_raw = archive.get("indices", b"")
            if not (fmt & VertexFormat.VERTEX):
                raise ValueError("У PolygonGroup отсутствует атрибут VERTEX")
            stride = vertex_stride(fmt)
            if count <= 0 or len(raw) != count * stride:
                raise ValueError("Некорректный размер вершинного буфера")
            # По спецификации текущего импортера VERTEX — первые 3 float.
            vertices = np.frombuffer(raw, dtype="<f4").reshape(count, stride // 4)[:, :3].copy()
            index_format = int(archive.get("indexFormat", 0))
            dtype = "<u2" if index_format == 0 else "<u4"
            indices = np.frombuffer(indices_raw, dtype=dtype).astype(np.uint32)
            if len(indices) != index_count or len(indices) % 3:
                raise ValueError("Число индексов не соответствует треугольникам")
            if len(indices) and int(indices.max()) >= count:
                raise ValueError("Индекс выходит за пределы массива вершин")
            faces = indices.reshape(-1, 3).astype(np.uint32)
            md = self.gl.MeshData(vertexes=vertices, faces=faces)
            self.mesh_item = self.gl.GLMeshItem(
                meshdata=md, smooth=False, drawFaces=True, drawEdges=True,
                edgeColor=(0.8, 0.85, 0.95, 1.0), shader="shaded"
            )
            self.view.addItem(self.mesh_item)
            center = vertices.mean(axis=0)
            self.view.opts["center"] = self.gl.Vector(center[0], center[1], center[2])
            extent = float(np.linalg.norm(vertices.max(axis=0) - vertices.min(axis=0)))
            self.view.opts["distance"] = max(extent * 2.2, 2.0)
        except Exception as exc:
            self.placeholder = QLabel(f"Не удалось отобразить геометрию:\n{exc}")
            self.placeholder.setAlignment(Qt.AlignCenter)
            self.layout().addWidget(self.placeholder)


class BlitzModWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("BlitzMod Studio")
        self.resize(1440, 900)
        self.scene = None
        self.current_path = None
        self._build_ui()
        self._build_actions()
        self.statusBar().showMessage("Откройте файл .sc2 или .sc2.dvpl")

    def _build_ui(self):
        self.setStyleSheet("""
            QMainWindow, QWidget { background: #202329; color: #e7eaf0; }
            QTreeWidget, QTableWidget { background: #292e36; alternate-background-color: #303640;
                border: 1px solid #3c434e; selection-background-color: #465d7c; }
            QHeaderView::section { background: #343b46; padding: 6px; border: 0; }
            QToolBar { background: #292e36; border: 0; spacing: 6px; padding: 5px; }
            QPushButton { background: #394555; border: 1px solid #53647a; padding: 7px 12px; }
            QPushButton:hover { background: #4a5c73; }
        """)
        splitter = QSplitter(Qt.Horizontal)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Структура сцены"])
        self.tree.setMinimumWidth(250)
        self.tree.itemSelectionChanged.connect(self._selection_changed)
        self.viewport = Viewport()
        right = QWidget()
        right_layout = QVBoxLayout(right)
        self.info = QLabel("Выберите узел или PolygonGroup")
        self.info.setWordWrap(True)
        self.props = QTableWidget(0, 3)
        self.props.setHorizontalHeaderLabels(["Свойство", "Тип", "Значение"])
        self.props.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.props.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.props.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.props.setAlternatingRowColors(True)
        self.props.cellDoubleClicked.connect(self.edit_selected_property)
        self.edit_property_button = QPushButton("Изменить выбранное свойство…")
        self.edit_property_button.clicked.connect(self.edit_selected_property)
        right_layout.addWidget(self.info)
        right_layout.addWidget(self.props, 1)
        right_layout.addWidget(self.edit_property_button)
        self._selected_node = None
        splitter.addWidget(self.tree)
        splitter.addWidget(self.viewport)
        splitter.addWidget(right)
        splitter.setSizes([280, 850, 310])
        self.setCentralWidget(splitter)
        self.setStatusBar(QStatusBar())

        toolbar = QToolBar("Основные действия")
        self.addToolBar(toolbar)
        for label, slot in [
            ("Открыть", self.open_file), ("Сохранить как", self.save_as),
            ("Импорт GLB", self.import_glb), ("Проверить сцену", self.validate_scene)
        ]:
            button = QPushButton(label)
            button.clicked.connect(slot)
            toolbar.addWidget(button)

    def _build_actions(self):
        menu = self.menuBar().addMenu("Файл")
        for label, slot in [("Открыть…", self.open_file), ("Сохранить как…", self.save_as), ("Выход", self.close)]:
            action = QAction(label, self)
            action.triggered.connect(slot)
            menu.addAction(action)
        edit = self.menuBar().addMenu("Модификация")
        action = QAction("Импортировать деталь из GLB…", self)
        action.triggered.connect(self.import_glb)
        edit.addAction(action)
        action = QAction("Проверить сцену", self)
        action.triggered.connect(self.validate_scene)
        edit.addAction(action)

    def open_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Открыть ресурс танка", "",
            "Blitz scene (*.sc2 *.sc2.dvpl *.dvpl);;Все файлы (*)"
        )
        if not path:
            return
        try:
            raw = Path(path).read_bytes()
            data = dvpl.unpack(raw) if raw[-4:] == b"DVPL" else raw
            self.scene = read_scene(data)
            self.current_path = path
            self._populate_tree()
            self.statusBar().showMessage(
                f"Загружено: {path} | SceneFileV2 v{self.scene.version} | "
                f"{len(self.scene.data_nodes)} DataNode | {len(self.scene.roots)} корней"
            )
            self.setWindowTitle(f"BlitzMod Studio — {Path(path).name}")
        except Exception as exc:
            QMessageBox.critical(self, "Ошибка открытия", str(exc))

    def _populate_tree(self):
        self._selected_node = None
        self.tree.clear()
        data_root = QTreeWidgetItem(["DataNodes"])
        self.tree.addTopLevelItem(data_root)
        for node in self.scene.data_nodes:
            label = f"{node.class_name}  [{node.node_id}]"
            if node.name:
                label += f" — {node.name}"
            item = QTreeWidgetItem([label])
            item.setData(0, Qt.UserRole, ("node", node))
            data_root.addChild(item)
        roots = QTreeWidgetItem(["Иерархия сцены"])
        self.tree.addTopLevelItem(roots)

        def add_node(parent_item, node):
            text = node.class_name
            if node.name:
                text += f" — {node.name}"
            if node.node_id is not None:
                text += f"  [id={node.node_id}]"
            item = QTreeWidgetItem([text])
            item.setData(0, Qt.UserRole, ("node", node))
            parent_item.addChild(item)
            for child in node.children:
                add_node(item, child)
        for node in self.scene.roots:
            add_node(roots, node)
        self.tree.expandToDepth(1)

    def _selection_changed(self):
        items = self.tree.selectedItems()
        if not items:
            return
        payload = items[0].data(0, Qt.UserRole)
        if not payload:
            return
        kind, node = payload
        self._selected_node = node
        self._show_archive(node.archive)
        if node.class_name == "PolygonGroup":
            self.viewport.show_polygon_group(node.archive)
            self.info.setText(
                f"PolygonGroup #{node.node_id} | "
                f"{node.archive.get('vertexCount', 0)} вершин | "
                f"{node.archive.get('indexCount', 0)} индексов"
            )
        else:
            self.viewport.clear()
            self.info.setText(f"{node.class_name} — {node.name or '(без имени)'}")

    def _show_archive(self, archive):
        rows = []
        for key, var in archive.items.items():
            value = var.value
            if var.type == TYPE_BYTE_ARRAY:
                shown = f"<{len(value)} байт>"
            elif var.type == TYPE_KEYED_ARCHIVE:
                shown = f"<KeyedArchive: {len(value)} свойств>"
            else:
                shown = repr(value)
                if len(shown) > 180:
                    shown = shown[:177] + "..."
            rows.append((key, TYPE_NAMES.get(var.type, str(var.type)), shown))
        self.props.setRowCount(len(rows))
        for row, values in enumerate(rows):
            for col, value in enumerate(values):
                self.props.setItem(row, col, QTableWidgetItem(str(value)))

    def edit_selected_property(self, row=None, column=None):
        """Редактирует поддерживаемые скалярные и векторные Variant без смены типа."""
        if self._selected_node is None:
            return
        if row is None:
            row = self.props.currentRow()
        if row < 0:
            return
        key_item = self.props.item(row, 0)
        if key_item is None:
            return
        key = key_item.text()
        archive = self._selected_node.archive
        protected = {
            "#id", "#childrenCount", "##name",
            "vertexCount", "vertexFormat", "indexCount", "indexFormat",
            "vertices", "indices", "primitiveType", "rhi_primitiveType", "packing",
        }
        if key in protected:
            QMessageBox.information(
                self, "Структурное свойство",
                f"Поле «{key}» защищено от прямого редактирования, "
                "чтобы не повредить ссылки и буферы геометрии."
            )
            return
        var = archive.get_variant(key)
        if var is None:
            return

        scalar_ints = {
            TYPE_INT8: (-128, 127), TYPE_UINT8: (0, 255),
            TYPE_INT16: (-32768, 32767), TYPE_UINT16: (0, 65535),
            TYPE_INT32: (-(2**31), 2**31 - 1),
            TYPE_UINT32: (0, 2**32 - 1),
            TYPE_INT64: (-(2**63), 2**63 - 1),
            TYPE_UINT64: (0, 2**64 - 1),
        }
        string_types = (TYPE_STRING, TYPE_WIDE_STRING, TYPE_FASTNAME, TYPE_FILEPATH)
        tuple_sizes = {
            TYPE_VECTOR2: 2, TYPE_VECTOR3: 3, TYPE_VECTOR4: 4,
            TYPE_COLOR: 4, TYPE_AABBOX3: 6,
            TYPE_MATRIX2: 4, TYPE_MATRIX3: 9, TYPE_MATRIX4: 16,
        }

        try:
            if var.type == TYPE_BOOLEAN:
                choices = ["Да", "Нет"]
                current = "Да" if var.value else "Нет"
                value, ok = QInputDialog.getItem(
                    self, "Изменение свойства", key, choices,
                    choices.index(current), False
                )
                if not ok:
                    return
                updated = Variant(var.type, value == "Да")
            elif var.type in string_types:
                value, ok = QInputDialog.getText(
                    self, "Изменение свойства", key, text=str(var.value)
                )
                if not ok:
                    return
                updated = Variant(var.type, value)
            elif var.type in scalar_ints:
                value, ok = QInputDialog.getText(
                    self, "Изменение свойства", f"{key} — целое число",
                    text=str(var.value)
                )
                if not ok:
                    return
                cleaned = value.strip()
                base = 0 if cleaned.lower().lstrip("+-").startswith("0x") else 10
                number = int(cleaned, base)
                low, high = scalar_ints[var.type]
                if not low <= number <= high:
                    raise ValueError(f"Допустимый диапазон: {low}…{high}")
                updated = Variant(var.type, number)
            elif var.type in (TYPE_FLOAT, TYPE_FLOAT64):
                value, ok = QInputDialog.getText(
                    self, "Изменение свойства", f"{key} — число",
                    text=str(var.value)
                )
                if not ok:
                    return
                number = float(value.strip().replace(",", "."))
                if not np.isfinite(number):
                    raise ValueError("Значение должно быть конечным числом")
                updated = Variant(var.type, number)
            elif var.type in tuple_sizes:
                count = tuple_sizes[var.type]
                current = ", ".join(str(x) for x in var.value)
                value, ok = QInputDialog.getText(
                    self, "Изменение свойства",
                    f"{key} — введите {count} чисел через запятую",
                    text=current
                )
                if not ok:
                    return
                parts = [x.strip() for x in value.replace(";", ",").split(",")]
                if len(parts) != count:
                    raise ValueError(f"Нужно ровно {count} чисел")
                numbers = tuple(float(x) for x in parts)
                if not all(np.isfinite(x) for x in numbers):
                    raise ValueError("Все значения должны быть конечными числами")
                updated = Variant(var.type, numbers)
            else:
                QMessageBox.information(
                    self, "Свойство только для чтения",
                    f"Редактирование типа «{TYPE_NAMES.get(var.type, var.type)}» "
                    "пока не поддерживается. Бинарные буферы и вложенные архивы "
                    "нельзя менять через обычное поле."
                )
                return

            # Проверяем сериализуемость нового значения до изменения архива.
            from .sc2.keyedarchive import write_variant
            import io
            probe = io.BytesIO()
            write_variant(probe, updated)
            archive.set(key, updated)
            self._show_archive(archive)
            self.props.selectRow(row)
            self.statusBar().showMessage(f"Изменено свойство: {key}")
        except (ValueError, OverflowError, TypeError, struct.error) as exc:
            QMessageBox.warning(self, "Некорректное значение", str(exc))

    def import_glb(self):
        if self.scene is None:
            QMessageBox.information(self, "Нет проекта", "Сначала откройте .sc2 файл.")
            return
        path, _ = QFileDialog.getOpenFileName(self, "Импорт геометрии Blender", "", "glTF Binary (*.glb)")
        if not path:
            return
        names = [n.name for root in self.scene.roots for n, _ in root.walk() if n.name]
        if not names:
            QMessageBox.warning(self, "Нет узлов", "В сцене не найдены именованные узлы.")
            return
        donor, ok = QInputDialog.getItem(self, "Узел-донор", "Копировать компонент и материал:", names, 0, False)
        if not ok:
            return
        parent, ok = QInputDialog.getItem(self, "Родитель", "Куда добавить новую деталь:", names, 0, False)
        if not ok:
            return
        name, ok = QInputDialog.getText(self, "Имя детали", "Имя нового узла:", text=Path(path).stem)
        if not ok or not name.strip():
            return
        try:
            from .gltf_io import load_glb
            from .addpart import add_part_clone
            meshes = load_glb(path)
            if not meshes:
                raise ValueError("В GLB не найдено геометрических примитивов")

            # Импортируем в копию: при ошибке исходная сцена останется нетронутой.
            import copy
            working_scene = copy.deepcopy(self.scene)
            added_names = []
            for index, mesh in enumerate(meshes, start=1):
                part_name = name.strip() if len(meshes) == 1 else f"{name.strip()}_{index:02d}"
                add_part_clone(working_scene, donor, parent, mesh, part_name)
                added_names.append(part_name)

            self.scene = working_scene
            self._populate_tree()
            self.statusBar().showMessage(
                f"Импортировано примитивов: {len(added_names)}"
            )
            QMessageBox.information(
                self, "Импорт завершён",
                f"Добавлено примитивов: {len(added_names)}\n"
                + "\n".join(added_names[:12])
                + ("\n…" if len(added_names) > 12 else "")
                + "\n\nИмпорт пока не применяет матрицы трансформации узлов glTF. "
                "Перед экспортом проверьте расположение, масштаб и материалы."
            )
        except Exception as exc:
            QMessageBox.critical(self, "Ошибка импорта", str(exc))

    def validate_scene(self):
        if self.scene is None:
            return
        errors, warnings = [], []
        ids = {}
        for node in self.scene.data_nodes:
            nid = node.node_id
            if nid is not None:
                if nid in ids:
                    errors.append(f"Повторяющийся DataNode id: {nid}")
                ids[nid] = node
            if node.class_name == "PolygonGroup":
                arc = node.archive
                count = int(arc.get("vertexCount", 0))
                fmt = int(arc.get("vertexFormat", 0))
                raw = arc.get("vertices", b"")
                try:
                    if not (fmt & VertexFormat.VERTEX):
                        errors.append(f"PolygonGroup #{nid}: отсутствует атрибут VERTEX")
                    stride = vertex_stride(fmt)
                    if count < 0:
                        errors.append(f"PolygonGroup #{nid}: отрицательный vertexCount={count}")
                    if len(raw) != count * stride:
                        errors.append(f"PolygonGroup #{nid}: vertices {len(raw)} != {count}*{stride}")
                    index_format = int(arc.get("indexFormat", 0))
                    if index_format not in (0, 1):
                        errors.append(
                            f"PolygonGroup #{nid}: неизвестный indexFormat={index_format}"
                        )
                        continue
                    unit = 2 if index_format == 0 else 4
                    indices = arc.get("indices", b"")
                    index_count = int(arc.get("indexCount", 0))
                    if len(indices) % unit:
                        errors.append(f"PolygonGroup #{nid}: неверный размер indices")
                        continue
                    actual_index_count = len(indices) // unit
                    if actual_index_count != index_count:
                        errors.append(
                            f"PolygonGroup #{nid}: indexCount={index_count}, "
                            f"в буфере {actual_index_count}"
                        )
                    if int(arc.get("primitiveType", 1)) == 1 and actual_index_count % 3:
                        errors.append(
                            f"PolygonGroup #{nid}: TriangleList содержит "
                            f"{actual_index_count} индексов (не кратно 3)"
                        )
                    if fmt & VertexFormat.VERTEX and count > 0 and len(raw) == count * stride:
                        dtype = "<u2" if index_format == 0 else "<u4"
                        values = np.frombuffer(indices, dtype=dtype)
                        if values.size and int(values.max()) >= count:
                            errors.append(
                                f"PolygonGroup #{nid}: индекс {int(values.max())} "
                                f"выходит за vertexCount={count}"
                            )
                except Exception as exc:
                    errors.append(f"PolygonGroup #{nid}: {exc}")
        if self.scene.trailing:
            warnings.append(f"После структуры SC2 осталось {len(self.scene.trailing)} байт")
        if not self.scene.polygon_groups():
            warnings.append("В DataNodes не найдено ни одного PolygonGroup")
        report = f"Проверка завершена.\nОшибок: {len(errors)}\nПредупреждений: {len(warnings)}"
        details = errors[:30] + warnings[:20]
        if details:
            report += "\n\n" + "\n".join(details)
        if errors:
            QMessageBox.warning(self, "Проверка сцены", report)
        else:
            QMessageBox.information(
                self, "Проверка сцены",
                report + "\n\nОшибок структуры не найдено."
            )
        self.statusBar().showMessage(report.replace("\n", " | "))

    def save_as(self):
        if self.scene is None:
            return
        default = self.current_path or "tank_modified.sc2"
        path, _ = QFileDialog.getSaveFileName(
            self, "Сохранить модификацию как", default,
            "SC2 (*.sc2);;DVPL (*.sc2.dvpl);;Все файлы (*)"
        )
        if not path:
            return
        try:
            data = write_scene(self.scene)
            if path.lower().endswith(".dvpl"):
                data = dvpl.pack(data)
            Path(path).write_bytes(data)
            self.statusBar().showMessage(f"Сохранено: {path} ({len(data)} байт)")
            QMessageBox.information(self, "Сохранение", f"Файл сохранён:\n{path}")
        except Exception as exc:
            QMessageBox.critical(self, "Ошибка сохранения", str(exc))


def main():
    app = QApplication.instance() or QApplication(sys.argv)
    window = BlitzModWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
