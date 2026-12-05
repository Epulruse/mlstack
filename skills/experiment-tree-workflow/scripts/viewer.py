"""Read-only Experiment Tree Viewer in a single terminal window."""
from __future__ import annotations

import argparse
import re
import time
from collections import defaultdict
from pathlib import Path

from rich.cells import set_cell_size
from rich.rule import Rule
from rich.segment import Segment
from rich.style import Style
from rich.text import Text
from textual import on
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, VerticalScroll
from textual.strip import Strip
from textual.widget import Widget
from textual.widgets import Button, DataTable, Input, Static

from validate import BLOCKING
from viewer_model import Store, best_lines, detail_text, fmt, recorded_comparisons, run_validate, scan_store
from viewer_i18n import SUPPORTED, make_t, resolve_lang


INK, DIM, ACCENT = "#e9e6e0", "#a49f96", "#eab987"
CANVAS, CARD, ACTIVE = "#161615", "#1d1c1a", "#292622"
EDGE, RED, AMBER = "#6e6a64", "#f0a49b", "#edc684"
MAP_BG = Style(color=INK, bgcolor=CANVAS)
STATUS = {
    "done": ("●", DIM), "running": ("◉", INK),
    "planned": ("○", DIM), "failed": ("×", RED),
    "pruned": ("−", DIM), "abandoned": ("−", DIM),
}
MODES = {"1": "graph", "2": "list", "3": "read", "4": "compare", "5": "findings"}


def plain(value):
    return re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]", "", str(value)).replace("\t", " ")


def short(node_id):
    return plain(node_id).partition("-")[0]


def status(node, ui):
    if node.gate_breached:
        return "!", ui("gate"), AMBER
    if node.status in STATUS:
        mark, color = STATUS[node.status]
        return mark, ui(node.status), color
    return "?", plain(node.status), AMBER


class Map(Widget, can_focus=True):
    def __init__(self):
        super().__init__(id="map")
        self.lines = {}
        self.tiles = {}
        self.xpos = self.ypos = 0
        self.bounds = (0, 0)
        self.drag = None

    def build(self, records, depths, selected, compact, pins, ui, *, center=False):
        card_width, card_height = (13, 3) if compact else (22, 4)
        row_step = card_height + 2
        first_depth = min((depths.get(node.id, 0) for node in records), default=0)
        columns = defaultdict(set)
        positions = {}
        for node in sorted(records, key=lambda item: (depths.get(item.id, 0), item.id)):
            depth = depths.get(node.id, 0) - first_depth
            parent_rows = [positions[parent][1] for parent in node.parents if parent in positions]
            row = parent_rows[0] if parent_rows else 0
            while row in columns[depth]:
                row += 1
            columns[depth].add(row)
            positions[node.id] = depth, row

        edges = [(parent, node.id) for node in records for parent in dict.fromkeys(node.parents)
                 if parent in positions and positions[parent][0] < positions[node.id][0]]
        lanes, lane_ends = {}, []
        for parent, child in sorted(edges, key=lambda edge: positions[edge[0]][0]):
            start, end = positions[parent][0], positions[child][0]
            if end - start == 1:
                continue
            lane = next((index for index, previous in enumerate(lane_ends) if previous <= start), len(lane_ends))
            if lane == len(lane_ends):
                lane_ends.append(end)
            else:
                lane_ends[lane] = end
            lanes[parent, child] = 2 + lane * 2

        top_pad = 4 + 2 * len(lane_ends)
        track_ranges = defaultdict(dict)
        for parent, child in edges:
            start, source_row = positions[parent]
            end, target_row = positions[child]
            source_y = top_pad + source_row * row_step + 1
            target_y = top_pad + target_row * row_step + 1
            if (parent, child) in lanes:
                lane_y = lanes[parent, child]
                track_ranges[start][parent, child, "out"] = (lane_y, source_y)
                track_ranges[end - 1][parent, child, "in"] = (lane_y, target_y)
            elif source_y != target_y:
                low, high = sorted((source_y, target_y))
                previous = track_ranges[start].get((parent,), (low, high))
                track_ranges[start][(parent,)] = (min(low, previous[0]), max(high, previous[1]))

        track_offsets, lefts = {}, {0: 2}
        for depth in range(max(columns, default=0)):
            end_rows = []
            for key, (low, high) in sorted(track_ranges[depth].items(), key=lambda entry: (entry[1], entry[0])):
                track = next((index for index, end in enumerate(end_rows) if end + 1 < low), len(end_rows))
                if track == len(end_rows):
                    end_rows.append(high)
                else:
                    end_rows[track] = high
                track_offsets[depth, key] = 1 + track * 2
            lefts[depth + 1] = lefts[depth] + card_width + max(5, len(end_rows) * 2 + 3)

        self.tiles = {node_id: (lefts[depth], top_pad + row * row_step, card_width, card_height)
                      for node_id, (depth, row) in positions.items()}
        edge_cells = defaultdict(lambda: defaultdict(dict))
        entrances = defaultdict(dict)
        labels = defaultdict(list)
        glyphs = " ╶╴─╷┌┐┬╵└┘┴│├┤┼"

        def route(points, owner, active):
            for (start_x, start_y), (end_x, end_y) in zip(points, points[1:]):
                while (start_x, start_y) != (end_x, end_y):
                    if start_x != end_x:
                        step_x = 1 if start_x < end_x else -1
                        next_x, next_y = start_x + step_x, start_y
                        outgoing, incoming = (1, 2) if step_x == 1 else (2, 1)
                    else:
                        step_y = 1 if start_y < end_y else -1
                        next_x, next_y = start_x, start_y + step_y
                        outgoing, incoming = (4, 8) if step_y == 1 else (8, 4)
                    for cell_x, cell_y, direction in ((start_x, start_y, outgoing), (next_x, next_y, incoming)):
                        owners = edge_cells[cell_y][cell_x]
                        mask, bright = owners.get(owner, (0, False))
                        owners[owner] = mask | direction, bright or active
                    start_x, start_y = next_x, next_y

        for parent, child in edges:
            left, top, _, _ = self.tiles[child]
            parent_x, parent_y, _, _ = self.tiles[parent]
            start_x, start_y = parent_x + card_width, parent_y + 1
            target_x, target_y = left - 1, top + 1
            start, end = positions[parent][0], positions[child][0]
            active = selected in (child, parent)
            if (parent, child) in lanes:
                lane_y = lanes[parent, child]
                outgoing_x = start_x + track_offsets[start, (parent, child, "out")]
                incoming_x = lefts[end - 1] + card_width + track_offsets[end - 1, (parent, child, "in")]
                points = [(start_x, start_y), (outgoing_x, start_y), (outgoing_x, lane_y),
                          (incoming_x, lane_y), (incoming_x, target_y), (target_x, target_y)]
                owner = parent, child
            else:
                turn = start_x + track_offsets.get((start, (parent,)), 1)
                points = [(start_x, start_y), (turn, start_y), (turn, target_y), (target_x, target_y)]
                owner = (parent,)
            route(points, owner, active)
            entrances[target_y][target_x] = active or entrances[target_y].get(target_x, False)

        for depth in columns:
            label = ui("root") if depth + first_depth == 0 else ui("depth", depth=depth + first_depth)
            labels[0].append((lefts[depth], card_width, label, Style(color=DIM)))
        for node in records:
            left, top, _, _ = self.tiles[node.id]
            mark, label, color = status(node, ui)
            selected_card = node.id == selected
            prefix = "›" if selected_card else " "
            pin = " ◈" if node.id in pins else ""
            heading = f"{prefix}{short(node.id)} {mark}{pin}" + ("" if compact else f" {label}")
            heading_color = color if mark in ("!", "×", "?") else ACCENT if selected_card else color
            node_lines = [(heading, heading_color), (plain(node.title).replace("\n", " "), INK), (fmt(node.primary_value), DIM)]
            if not compact:
                node_lines.append((ui("merge") if len(node.parents) > 1 else "", DIM))
            for row, (wording, foreground) in enumerate(node_lines):
                style = Style(color=foreground, bgcolor=ACTIVE if selected_card else CARD, bold=selected_card and row == 1)
                labels[top + row].append((left, card_width, " " + wording, style))

        self.lines = {}
        for row in edge_cells.keys() | labels.keys():
            spans = {}
            for col, owners in edge_cells[row].items():
                mask, bright = max(owners.values(), key=lambda entry: (entry[1], entry[0] == 3))
                spans[col] = (1, glyphs[mask], Style(color=ACCENT if bright else EDGE))
            spans.update({col: (1, "▸", Style(color=ACCENT if bright else EDGE))
                          for col, bright in entrances[row].items()})
            spans.update({left: (width, text, style) for left, width, text, style in labels[row]})
            segments, cursor = [], 0
            for left, (width, text, style) in sorted(spans.items()):
                if left < cursor:
                    continue
                if left > cursor:
                    segments.append(Segment(" " * (left - cursor), MAP_BG))
                segments.append(Segment(set_cell_size(text, width), style))
                cursor = left + width
            self.lines[row] = Strip(segments, cursor)
        self.bounds = (max((left + width + 2 for left, _, width, _ in self.tiles.values()), default=0),
                       max((top + height + 2 for _, top, _, height in self.tiles.values()), default=0))
        if center:
            self.reveal(selected, center=True)
        else:
            self.pan(0, 0)

    def pan(self, across, down):
        self.xpos = max(0, min(self.xpos + across, max(0, self.bounds[0] - self.size.width)))
        self.ypos = max(0, min(self.ypos + down, max(0, self.bounds[1] - self.size.height)))
        self.refresh()

    def reveal(self, node_id, *, center=False):
        if node_id in self.tiles:
            left, top, width, height = self.tiles[node_id]
            if center or left < self.xpos or left + width > self.xpos + self.size.width:
                self.xpos = left + width // 2 - self.size.width // 2
            if center or top < self.ypos or top + height > self.ypos + self.size.height:
                self.ypos = top + height // 2 - self.size.height // 2
        self.pan(0, 0)

    def vertical_neighbor(self, node_id, key):
        tile = self.tiles.get(node_id)
        if tile is None:
            return None
        column, row, _, _ = tile
        direction = 1 if key == "down" else -1
        best = min(
            ((direction * (top - row), candidate)
             for candidate, (left, top, _, _) in self.tiles.items()
             if left == column and direction * (top - row) > 0),
            default=None,
        )
        return best[1] if best else None

    def horizontal_neighbor(self, node_id, key):
        tile = self.tiles.get(node_id)
        if tile is None:
            return None
        column, row, _, _ = tile
        direction = 1 if key == "right" else -1
        best = min(
            ((direction * (left - column), abs(top - row), top, candidate)
             for candidate, (left, top, _, _) in self.tiles.items()
             if direction * (left - column) > 0),
            default=None,
        )
        return best[-1] if best else None

    def render_line(self, row):
        content = self.lines.get(row + self.ypos)
        if content is None or content.cell_length <= self.xpos:
            return Strip.blank(self.size.width, MAP_BG)
        return content.crop(self.xpos, self.xpos + self.size.width).adjust_cell_length(self.size.width, MAP_BG)

    def on_resize(self):
        self.reveal(self.app.selected)

    def on_mouse_down(self, event):
        if event.button == 1:
            self.drag = (event.screen_x, event.screen_y, self.xpos, self.ypos)
            self.capture_mouse()

    def on_mouse_move(self, event):
        if self.drag is not None:
            start_x, start_y, left, top = self.drag
            self.xpos = left - (event.screen_x - start_x)
            self.ypos = top - (event.screen_y - start_y)
            self.pan(0, 0)

    def on_mouse_up(self, event):
        if self.drag is None:
            return
        start_x, start_y, _, _ = self.drag
        self.drag = None
        self.release_mouse()
        if (event.screen_x, event.screen_y) == (start_x, start_y):
            offset = event.get_content_offset(self)
            if offset is not None:
                target_x, target_y = offset.x + self.xpos, offset.y + self.ypos
                for node_id, (left, top, width, height) in self.tiles.items():
                    if left <= target_x < left + width and top <= target_y < top + height:
                        self.app.select(node_id)
                        break

    def on_mouse_scroll_down(self, event):
        self.pan(5, 0) if event.shift else self.pan(0, 3)
        event.stop()

    def on_mouse_scroll_up(self, event):
        self.pan(-5, 0) if event.shift else self.pan(0, -3)
        event.stop()


class ViewerApp(App):
    BINDINGS = [Binding("tab,shift+tab", "focus_pane", show=False, priority=True)]
    CSS = """
    Screen { background: #161615; color: #e9e6e0; }
    #top { height: 2; padding: 0 2; }
    #heading { width: 1fr; height: 1; }
    #status { width: auto; height: 1; max-width: 48%; }
    #modes { height: 2; padding: 0 1; border-bottom: solid #383633; }
    #modes Button { height: 1; min-width: 1; width: auto; border: none; padding: 0 1; background: #161615; color: #a49f96; }
    #modes Button.current { color: #eab987; text-style: bold; }
    #modes Button:hover, #modes Button:focus { background: #292622; color: #e9e6e0; }
    #body { height: 1fr; }
    #map { width: 1fr; height: 1fr; }
    #index { width: 1fr; height: 1fr; padding: 1 1; background: #161615; }
    #index > .datatable--header { background: #1d1c1a; color: #a49f96; }
    #index > .datatable--cursor { background: #292622; color: #e9e6e0; }
    #index:focus > .datatable--cursor { background: #3b3027; color: #e9e6e0; }
    #inspector { width: 39; padding: 1 2; height: 1fr; border-left: solid #383633; scrollbar-color: #6e6a64; scrollbar-background: #161615; }
    #inspector.full { width: 1fr; border-left: none; }
    #inspector:focus { border-left: solid #a98464; }
    .reading #map { width: 42%; }
    .reading #inspector { width: 58%; }
    .narrow #inspector { width: 30; padding: 1; }
    .narrow #inspector.full { width: 1fr; }
    .narrow.reading #inspector { width: 1fr; }
    .stacked.tabular #body { layout: vertical; }
    .stacked.tabular #index { width: 1fr; }
    .stacked.tabular #inspector { width: 1fr; border-left: none; border-top: solid #383633; }
    .stacked.tabular #inspector:focus { border-top: solid #a98464; }
    #comparison-divider { height: 1; margin-top: 1; }
    #search { display: none; height: 3; margin: 0 1; background: #161615; border: round #6e6a64; color: #e9e6e0; }
    #search:focus { border: round #eab987; }
    #search.active { display: block; }
    #foot { height: 2; padding: 0 2; border-top: solid #383633; }
    #keys { display: none; height: auto; padding: 0 2 1 2; }
    #keys.open { display: block; }
    """

    def __init__(self, root: Path, lang: str | None = None):
        super().__init__()
        self.root = root.resolve()
        self.lang = resolve_lang(lang)
        self.tr = make_t(self.lang)
        self.store = Store(root=self.root)
        self.selected = None
        self.mode, self.previous = "graph", "graph"
        self.compact, self.focus_lineage, self.full_record = True, False, False
        self.search_text, self.searching = "", False
        self.before_search = None
        self.read_from = "graph"
        self.table_rows = ()
        self.table_signature = None
        self.row_memory = {}
        self.pins = []
        self.help_open = False
        self.findings = []
        self.refreshing = self.checking = self._validation_running = False
        self.refresh_ms = self.validation_ms = None
        self.refresh_error = self.validator_error = None
        self._generation = 0
        self._graph_signature = None
        self._recorded = None

    def ui(self, key, **values):
        return self.tr(f"ui.{key}", **values)

    def compose(self) -> ComposeResult:
        with Horizontal(id="top"):
            yield Static(id="heading")
            yield Static(id="status")
        with Horizontal(id="modes"):
            for key, mode in MODES.items():
                yield Button(f"{key} {self.ui(mode)}", id=f"tab-{mode}", compact=True)
        yield Input(placeholder=self.ui("search_prompt"), id="search")
        with Horizontal(id="body"):
            yield Map()
            yield DataTable(id="index", cursor_type="row", show_row_labels=False)
            with VerticalScroll(id="inspector"):
                yield Static(id="content")
                yield Static(Rule(style="#383633"), id="comparison-divider")
                yield Static(id="comparison-records")
        yield Static(id="foot")
        yield Static(id="keys")

    def on_mount(self):
        self.refresh_ui()
        self.focus_view()
        self.reload()

    def on_resize(self, event):
        narrow = event.size.width < 95
        self.screen.set_class(narrow, "narrow")
        self.screen.set_class(event.size.width < 115, "stacked")
        for graph in self.query(Map):
            graph.display = self.mode == "graph" or (self.mode == "read" and not narrow)
            if not graph.display and self.focused is graph:
                self.query_one("#inspector", VerticalScroll).focus()

    def matching(self):
        return [node for node in self.store.ordered()
                if self.search_text.casefold() in f"{node.id} {node.title}".casefold()]

    def close_search(self, *, cancel=False):
        if cancel and self.before_search in self.store.nodes:
            self.selected = self.before_search
        self.searching, self.search_text = False, ""
        field = self.query_one(Input)
        field.value = ""
        field.remove_class("active")
        self.mode = self.previous if cancel or self.previous in ("graph", "list", "read") else "graph"

    @on(Input.Changed)
    def search_changed(self, event):
        if self.searching:
            self.search_text = event.value.strip()
            matches = self.matching()
            if matches:
                self.selected = matches[0].id
            self.refresh_ui()

    @on(Input.Submitted)
    def search_submitted(self):
        if self.matching():
            self.close_search()
            self.refresh_ui(center=True)
            self.focus_view()

    @on(Button.Pressed)
    def tab(self, event):
        self.switch(event.button.id.removeprefix("tab-"))

    def switch(self, mode):
        if self.searching:
            self.close_search()
        if mode == "read" and self.mode in ("graph", "list"):
            self.read_from = self.mode
        self.mode, self.full_record = mode, False
        self.refresh_ui(center=True)
        self.focus_view()

    def focus_view(self):
        target = self.query_one("#inspector", VerticalScroll)
        if self.mode == "graph":
            target = self.query_one(Map)
        elif self.query_one(DataTable).display:
            target = self.query_one(DataTable)
        target.focus()

    def action_focus_pane(self):
        if self.searching:
            return
        inspector = self.query_one("#inspector", VerticalScroll)
        target = next((pane for pane in (self.query_one(Map), self.query_one(DataTable)) if pane.display), inspector)
        (target if self.focused is inspector else inspector).focus()

    def select(self, node_id):
        self.selected, self.full_record = node_id, False
        self.refresh_ui()
        self.query_one(Map).reveal(node_id)
        self.query_one("#inspector", VerticalScroll).scroll_home(animate=False)

    def pinned_nodes(self):
        return [self.store.nodes[node_id] for node_id in self.pins if node_id in self.store.nodes]

    def current_row(self):
        index = self.query_one(DataTable).cursor_row
        return self.table_rows[index] if 0 <= index < len(self.table_rows) else None

    def render_rows(self):
        table = self.query_one(DataTable)
        columns, rows = (), []
        if self.mode in ("list", "compare"):
            records = self.matching() if self.mode == "list" else self.pinned_nodes()
            columns = ((self.ui("node"), 28), (self.ui("status"), 16),
                       (self.ui("primary"), 12), (self.ui("dataset"), 14))
            for node in records:
                mark, label, color = status(node, self.ui)
                pin = "◈ " if node.id in self.pins and self.mode == "list" else ""
                title = Text(f"{pin}{short(node.id)}  {' '.join(plain(node.title).split())}", no_wrap=True, overflow="ellipsis")
                rows.append((node.id, (title, Text(f"{mark} {label}", style=color),
                                       Text(fmt(node.primary_value)), Text(plain(node.identity or self.ui("undeclared"))))))
        elif self.mode == "findings":
            columns = ((self.ui("severity"), 11), (self.ui("record"), 19), (self.ui("rule"), 32))
            for index, finding in enumerate(self.findings):
                blocking = finding.severity == BLOCKING
                grade = "! " + self.ui("blocking") if blocking else "· " + self.ui("advisory")
                rows.append((str(index), (Text(grade, style=RED if blocking else AMBER),
                                          Text(plain(finding.record_id)), Text(plain(finding.rule)))))

        table.display = self.mode == "list" or bool(rows)
        self.screen.set_class(table.display, "tabular")
        keys = tuple(key for key, _ in rows)
        signature = (self.mode, columns, tuple(rows))
        if signature != self.table_signature:
            old_index = table.cursor_row
            self.table_signature, self.table_rows = signature, keys
            table.clear(columns=True)
            table.show_header = bool(rows)
            if rows:
                for label, width in columns:
                    table.add_column(label, width=width)
                for key, cells in rows:
                    table.add_row(*cells, key=key)
                preferred = self.selected if self.mode == "list" else self.row_memory.get(self.mode)
                row = keys.index(preferred) if preferred in keys else min(max(0, old_index), len(keys) - 1)
                table.move_cursor(row=row, column=0)
            if not table.display and self.focused is table:
                self.query_one("#inspector", VerticalScroll).focus()
        elif self.mode == "list" and self.selected in keys and self.current_row() != self.selected:
            table.move_cursor(row=keys.index(self.selected), column=0)

    @on(DataTable.RowHighlighted)
    def row_highlighted(self, event):
        key = event.row_key.value
        if not event.data_table.display or self.current_row() != key:
            return
        self.row_memory[self.mode] = key
        if self.mode == "list" and key in self.store.nodes and key != self.selected:
            self.selected, self.full_record = key, False
            self.refresh_panel(reset_scroll=True)
        elif self.mode in ("compare", "findings"):
            self.refresh_panel(reset_scroll=True)

    @on(DataTable.RowSelected)
    def row_selected(self, event):
        key = event.row_key.value
        if self.searching:
            self.search_submitted()
        elif self.mode == "list" and key in self.store.nodes:
            self.selected = key
            self.switch("read")
        elif self.mode == "findings" and key == self.current_row():
            self.jump_to_finding()

    def jump_to_finding(self):
        index = self.current_row()
        if index is not None and self.findings[int(index)].record_id in self.store.nodes:
            self.selected = self.findings[int(index)].record_id
            self.switch("graph")

    def refresh_panel(self, *, reset_scroll=False):
        self.query_one("#content", Static).update(self.panel())
        self.query_one("#comparison-divider", Static).display = self.mode == "compare" and bool(self.store.comparisons)
        records = self.query_one("#comparison-records", Static)
        records.display = self.mode == "compare" and bool(self.store.comparisons)
        if records.display:
            if self._recorded is None:
                text = Text(self.ui("recorded") + "\n", style=f"bold {DIM}")
                text.append_text(recorded_comparisons(self.store, self.tr))
                self._recorded = text
            records.update(self._recorded)
        if reset_scroll:
            self.query_one("#inspector", VerticalScroll).scroll_home(animate=False)

    def scope(self):
        if not self.selected or (not self.focus_lineage and self.mode != "read"):
            return self.store.ordered()
        visible = {self.selected}
        if self.mode == "read":
            visible.update(self.store.nodes[self.selected].parents)
            visible.update(self.store.children.get(self.selected, []))
        else:
            for adjacent in (lambda node_id: self.store.nodes[node_id].parents, lambda node_id: self.store.children.get(node_id, [])):
                stack, seen = [self.selected], set()
                while stack:
                    node_id = stack.pop()
                    if node_id in self.store.nodes and node_id not in seen:
                        seen.add(node_id)
                        stack.extend(adjacent(node_id))
                visible.update(seen)
        return [node for node in self.store.ordered() if node.id in visible]

    def refresh_status(self):
        blocking = sum(item.severity == BLOCKING for item in self.findings)
        marker = Text(no_wrap=True, overflow="ellipsis")
        if blocking:
            marker.append(f"! {blocking} {self.ui('blocking')}  ", style=f"bold {RED}")
        elif self.findings:
            marker.append(f"· {self.ui('finding_count', count=len(self.findings))}  ", style=AMBER)
        if self.refreshing or self.checking:
            marker.append(self.ui("loading" if self.refreshing else "checking"), style=DIM)
        elif self.refresh_error or self.validator_error or self.store.errors:
            marker.append("! " + self.ui("scan_warnings"), style=RED)
        elif not self.findings:
            marker.append(self.ui("readonly"), style=DIM)
        self.query_one("#status", Static).update(marker)

    def refresh_ui(self, *, center=False):
        self.refresh_status()
        header = Text("mlstack", style=f"bold {INK}", no_wrap=True, overflow="ellipsis")
        header.append(f"  /  {plain(self.root.name)} · {self.ui('nodes', count=len(self.store.nodes))}", style=DIM)
        if self.focus_lineage and self.mode == "graph":
            header.append(" · " + self.ui("local"), style=ACCENT)
        self.query_one("#heading", Static).update(header)
        for key, mode in MODES.items():
            button = self.query_one(f"#tab-{mode}", Button)
            button.set_class(mode == self.mode, "current")
            label = self.ui(mode)
            if mode == "compare" and self.pins:
                label += f" {len(self.pins)}"
            label = f"{'›' if mode == self.mode else ' '}{key} {label}"
            if label != button.label.plain:
                button.label = label
                button.refresh(layout=True)
        self.screen.set_class(self.mode == "read", "reading")
        graph = self.query_one(Map)
        graph.display = self.mode == "graph" or (self.mode == "read" and not self.screen.has_class("narrow"))
        if self.mode in ("graph", "read"):
            signature = (id(self.store), self.mode, self.focus_lineage, self.selected, self.compact, tuple(self.pins))
            if signature != self._graph_signature:
                graph.build(self.scope(), self.store.depths, self.selected, self.compact, self.pins, self.ui)
                self._graph_signature = signature
            if center:
                self.call_after_refresh(graph.reveal, self.selected, center=True)
        self.render_rows()
        inspector = self.query_one("#inspector", VerticalScroll)
        inspector.set_class(not graph.display and not self.query_one(DataTable).display, "full")
        self.refresh_panel(reset_scroll=center)
        self.refresh_keys()

    def refresh_keys(self):
        if self.searching:
            keys = (("↑↓", "choose"), ("Enter", "jump"), ("Esc", "cancel"))
        elif self.mode == "findings":
            keys = (("Enter/g", "jump_node"), ("Tab", "focus"), ("?", "keys"))
        elif self.mode == "compare":
            keys = (("c", "remove"), ("C", "clear"), ("Tab", "focus")) if self.pinned_nodes() else ()
            keys += (("1", "graph"), ("2", "list"), ("?", "keys"))
        elif self.mode == "read":
            keys = (("↑↓", "scroll"), ("Tab", "focus"), ("v", "full"), ("Esc", "back"), ("?", "keys"))
        else:
            keys = (("/", "search"), ("Enter", "read"), ("Tab", "focus"), ("c", "pin"), ("?", "keys"))
        footer = Text(no_wrap=True, overflow="ellipsis")
        for key, label in keys:
            if footer:
                footer.append("   ")
            footer.append(key, style=f"bold {INK}")
            footer.append(" " + self.ui(label), style=DIM)
        self.query_one("#foot", Static).update(footer)
        help_panel = self.query_one("#keys", Static)
        help_panel.set_class(self.help_open and not self.searching, "open")
        if self.help_open:
            rows = (
                (("Tab", "focus"), ("↑ ↓", "move_vertical")),
                (("← →", "move_horizontal"), ("Enter", "read"), ("Esc", "back")),
                (("WASD", "pan"), ("− / +", "density"), ("f", "center"), ("l", "local")),
                (("v", "full"), ("r", "refresh"), ("c", "pin"), ("C", "unpin_all"), ("q", "quit")),
            )
            help_panel.update(Text("\n".join("    ".join(f"{key}  {self.ui(label)}" for key, label in row)
                                           for row in rows), style=DIM))

    def panel(self):
        node = self.store.nodes.get(self.selected)
        if self.searching and not self.table_rows:
            return Text(self.ui("no_match"), style=DIM)
        if self.mode == "findings":
            text = Text(self.ui("findings") + "\n\n", style=f"bold {INK}")
            for ms, label in ((self.refresh_ms, "scanned"), (self.validation_ms, "validated")):
                if ms is not None:
                    text.append(self.ui(label, ms=ms) + "\n", style=DIM)
            for error, label in ((self.refresh_error, "scan_error"), (self.validator_error, "validation_error")):
                if error:
                    text.append(self.ui(label, error=plain(error)) + "\n", style=RED)
            for record_id, error in self.store.errors:
                text.append(f"{plain(record_id)}: {plain(error)}\n", style=AMBER)
            index = self.current_row()
            if index is None:
                if self.refreshing or self.checking:
                    text.append(self.ui("loading" if self.refreshing else "checking"), style=DIM)
                elif not self.refresh_error and not self.validator_error:
                    text.append(self.ui("no_findings"), style=DIM)
            else:
                finding = self.findings[int(index)]
                blocking = finding.severity == BLOCKING
                grade = self.ui("blocking" if blocking else "advisory")
                text.append(f"\n{grade}  {plain(finding.record_id)}\n", style=RED if blocking else AMBER)
                text.append(plain(finding.rule) + "\n\n", style=DIM)
                text.append(plain(finding.detail))
            return text
        if self.mode == "compare":
            samples = self.pinned_nodes()
            if not samples:
                text = Text(self.ui("no_pins") + "\n", style=f"bold {INK}")
                text.append(self.ui("pin_hint") + "\n", style=DIM)
                text.append(self.ui("temporary") + "\n", style=DIM)
                return text
            text = Text(self.ui("pin_count", count=len(samples)) + "\n\n", style=f"bold {INK}")
            if len(samples) == 1:
                text.append(self.ui("another") + "\n\n", style=DIM)
            keys = {(item.primary, item.identity) for item in samples}
            if len(samples) > 1 and any(not item.identity for item in samples):
                text.append(self.ui("unknown_data") + "\n", style=AMBER)
            elif len(samples) > 1 and len(keys) != 1:
                text.append(self.ui("mismatch") + "\n", style=AMBER)
            if any(item.primary_value is None for item in samples):
                text.append(self.ui("missing_readout") + "\n", style=DIM)
            current = self.store.nodes.get(self.current_row())
            if current is not None:
                text.append(f"\n{plain(current.id)}\n", style=DIM)
                text.append(plain(current.title) + "\n", style=f"bold {INK}")
                text.append(f"{fmt(current.primary_value)}  {plain(current.primary[0] or '—')}\n", style=DIM)
                mark, label, color = status(current, self.ui)
                text.append(f"{mark} {label}\n", style=color)
            return text
        if node is None:
            return Text(self.ui("no_match" if self.searching else "no_nodes"), style=DIM)
        if self.full_record:
            text = detail_text(self.store, node, self.tr)
            for line in best_lines(self.store, self.tr):
                text.append("\n")
                text.append_text(line)
            return text
        mark, label, color = status(node, self.ui)
        text = Text(plain(node.id) + "\n", style=DIM)
        text.append(plain(node.title) + "\n", style=f"bold {INK}")
        text.append(f"{mark} {label}", style=color)
        if node.id in self.pins:
            text.append("  ·  " + self.ui("pinned"), style=DIM)
        metric, direction = node.primary
        if node.primary_value is not None:
            arrow = "↓" if direction == "minimize" else "↑" if direction == "maximize" else ""
            text.append(f"\n\n{fmt(node.primary_value)}", style=f"bold {INK}")
            text.append(f"  {plain(metric)} {arrow}", style=DIM)
        elif node.status == "done":
            text.append("\n\n" + self.tr("detail.missing_primary").strip(), style=AMBER)
        text.append(f"\n{plain(node.identity or self.ui('identity_missing'))}", style=DIM)
        for heading, content in (("hypothesis", node.hypothesis), ("analysis", node.analysis)):
            text.append(f"\n\n{self.ui(heading)}\n", style=f"bold {INK}")
            text.append(plain(content or self.ui("not_recorded")), style=INK)
        parents = "  ".join(plain(parent) for parent in node.parents) or self.ui("no_parents")
        text.append(f"\n\n{self.ui('parents')}\n{parents}", style=DIM)
        return text

    def reload(self):
        start_worker = not self.refreshing
        self._generation += 1
        self.refreshing = self.checking = True
        self.findings = []
        self.refresh_error = self.validator_error = self.validation_ms = None
        self.refresh_diagnostics()
        if start_worker:
            self.queue_scan()

    def refresh_diagnostics(self):
        self.refresh_status()
        if self.mode == "findings":
            self.render_rows()
            self.focus_view()
            self.refresh_panel()

    def queue_scan(self):
        generation = self._generation

        def work():
            try:
                store = scan_store(self.root, self.tr)
            except Exception as error:
                store, error_text = None, f"{type(error).__name__}: {error}"
            else:
                error_text = None
            self.post_result(self.apply_store, generation, store, error_text)

        self.run_worker(work, thread=True, group="store-scan", exit_on_error=False)

    def post_result(self, callback, *values):
        try:
            self.call_from_thread(callback, *values)
        except RuntimeError:
            if self.is_running:
                raise

    def apply_store(self, generation, store, error):
        if generation != self._generation:
            self.queue_scan()
            return
        self.refreshing = False
        if error is not None:
            self.refresh_error, self.checking = error, False
            self.refresh_diagnostics()
            return
        self.store, self.refresh_ms = store, store.scan_ms
        self._recorded = None
        self.pins = [node_id for node_id in self.pins if node_id in store.nodes]
        needs_selection = self.selected not in store.nodes
        if needs_selection:
            self.selected = max(store.nodes, key=lambda node_id: (store.depths.get(node_id, 0), node_id), default=None)
            self.full_record = False
        self.refresh_ui(center=needs_selection)
        self.queue_validation()

    def queue_validation(self):
        if self.refreshing or not self.checking or self._validation_running:
            return
        self._validation_running = True
        generation, store = self._generation, self.store

        def work():
            started = time.perf_counter()
            result = run_validate(store.root, store.files)
            self.post_result(self.finish_check, generation, result, (time.perf_counter() - started) * 1000)

        self.run_worker(work, thread=True, group="store-validation", exit_on_error=False)

    def finish_check(self, generation, result, ms):
        self._validation_running = False
        if generation != self._generation:
            self.queue_validation()
            return
        self.findings, self.validator_error = result
        self.checking, self.validation_ms = False, ms
        self.refresh_diagnostics()

    def on_key(self, event):
        key = event.key
        if self.searching:
            if key == "escape":
                self.close_search(cancel=True)
                self.refresh_ui()
                self.focus_view()
            elif key in ("up", "down"):
                self.move_selection(key, self.matching())
            else:
                return
            event.prevent_default()
            event.stop()
            return
        if key in MODES:
            self.switch(MODES[key])
        elif key == "question_mark" or (key == "escape" and self.help_open):
            self.help_open = not self.help_open
            self.refresh_keys()
        elif key == "escape" and self.mode == "read":
            self.switch(self.read_from)
        elif key == "enter" and self.mode == "graph" and self.selected in self.store.nodes:
            self.switch("read")
        elif key == "q":
            self.exit()
        elif key == "r":
            self.reload()
        elif key == "slash":
            self.before_search = self.selected
            self.previous, self.mode, self.searching = self.mode, "list", True
            field = self.query_one(Input)
            field.add_class("active")
            field.focus()
            self.refresh_ui()
        elif key in ("minus", "plus", "equals") and self.mode in ("graph", "read"):
            self.compact = key == "minus"
            self.refresh_ui(center=True)
        elif key == "f":
            self.query_one(Map).reveal(self.selected, center=True)
        elif key in ("w", "a", "s", "d") and self.mode in ("graph", "read"):
            across, down = {"w": (0, -3), "a": (-6, 0), "s": (0, 3), "d": (6, 0)}[key]
            self.query_one(Map).pan(across, down)
        elif key == "l" and self.mode == "graph":
            self.focus_lineage = not self.focus_lineage
            self.refresh_ui(center=True)
        elif key == "v" and self.mode not in ("compare", "findings"):
            self.full_record = not self.full_record
            self.refresh_panel(reset_scroll=True)
            if self.full_record:
                self.query_one("#inspector", VerticalScroll).focus()
            else:
                self.focus_view()
        elif key in ("C", "shift+c") and self.mode == "compare":
            self.pins.clear()
            self.refresh_ui()
        elif key == "c":
            if self.mode == "compare":
                target = self.current_row()
                if self.focused is not self.query_one(DataTable) or target not in self.pins:
                    return
                self.pins.remove(target)
            elif self.mode == "findings":
                return
            elif self.selected in self.pins:
                self.pins.remove(self.selected)
            elif self.selected is not None:
                self.pins.append(self.selected)
            self.refresh_ui()
        elif key == "g" and self.mode == "findings":
            self.jump_to_finding()
        elif key in ("up", "down", "left", "right") and isinstance(self.focused, Map):
            graph = self.focused
            if not graph.display:
                return
            if key in ("up", "down"):
                target = graph.vertical_neighbor(self.selected, key)
            else:
                target = graph.horizontal_neighbor(self.selected, key)
            if target is not None:
                self.select(target)
        else:
            return
        event.prevent_default()
        event.stop()

    def move_selection(self, key, records):
        visible = [item.id for item in records]
        if not visible:
            return
        index = visible.index(self.selected) if self.selected in visible else 0
        target = min(len(visible) - 1, max(0, index + (1 if key == "down" else -1)))
        self.select(visible[target])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=Path.cwd(), type=Path, help="store root (default: cwd)")
    parser.add_argument("--lang", choices=SUPPORTED, help="interface language (default: system locale)")
    args = parser.parse_args(argv)
    ViewerApp(args.root, lang=args.lang).run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
