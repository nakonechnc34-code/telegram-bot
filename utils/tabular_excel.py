"""Read tabular imports without loading drawing parts into Pillow."""
from openpyxl.chartsheet import Chartsheet
from openpyxl.reader.excel import ExcelReader
from openpyxl.worksheet._reader import WorksheetReader


class _TabularReader(ExcelReader):
    def read_chartsheet(self, sheet, rel):
        # Even read_only loads chartsheet drawings. Preserve active sheet indices.
        self.wb._add_sheet(Chartsheet(parent=self.wb, title=sheet.name))

    def read_worksheets(self):
        if self.read_only:
            return super().read_worksheets()

        # Timesheets need merged cells, which read_only omits. Bind only
        # cells and merges via openpyxl 3.1, never follow drawing relations.
        for sheet, rel in self.parser.find_sheets():
            if rel.target not in self.valid_files:
                continue
            if "chartsheet" in rel.Type:
                self.read_chartsheet(sheet, rel)
                continue
            ws = self.wb.create_sheet(sheet.name)
            ws.sheet_state = sheet.state
            with self.archive.open(rel.target) as src:
                reader = WorksheetReader(ws, src, self.shared_strings, True, False)
                reader.bind_cells()
                reader.bind_merged_cells()


def load_tabular_workbook(source, *, read_only):
    reader = _TabularReader(source, read_only=read_only, data_only=True)
    try:
        reader.read()
        return reader.wb
    except Exception:
        reader.archive.close()
        raise
