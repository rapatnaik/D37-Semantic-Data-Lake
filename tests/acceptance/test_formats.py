"""Real, independently specified fixtures for the supported library readers."""
import importlib
import tempfile
import unittest
from pathlib import Path

from agents.investigator.discovery import discover


class FormatAcceptance(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def tool(self, path, name, parameters=None):
        api = importlib.import_module('agents.investigator.tools')
        before = path.read_bytes()
        inventory = discover(self.root)
        source = next(s for s in inventory.sources if s.relative_path == path.name)
        component = next(c for c in inventory.components if source.source_id in c.source_ids)
        result = api.run_tool(name, component=component, sources=[source],
                              parameters=parameters or {}, context=api.ExecutionContext(
                                  self.root, self.root / 'analysis'))
        result.validate_references(inventory)
        self.assertEqual(path.read_bytes(), before)
        return result

    def test_parquet(self):
        import pandas as pd
        path = self.root / 'patients.parquet'
        pd.DataFrame({'id': [1, 2], 'age': [20, None],
                      'visit_date': [pd.Timestamp('2026-01-01'), pd.NaT]}).to_parquet(path)
        result = self.tool(path, 'table.inspect')
        self.assertEqual(result.status, 'complete')
        self.assertEqual(result.measurements['columns']['age']['null_count'], 1)
        self.assertEqual(result.measurements['row_count'], 2)
        normalized = self.tool(path, 'table.write')
        self.assertEqual(normalized.status, 'complete', normalized.limitations)
        artifact = next(a for a in normalized.artifacts if a.relative_path.endswith('.parquet'))
        self.assertEqual(pd.read_parquet(self.root / 'analysis' / artifact.relative_path)['visit_date'].isna().sum(), 1)

    def test_nested_json_parquet_keeps_absent_keys_and_list_values(self):
        import json
        import pyarrow.parquet as pq

        path = self.root / 'cases.json'
        records = [{'case': {'age': None}, 'images': []},
                   {'case': {'topic': 'example'}, 'images': ['a', 'b']}]
        path.write_text(json.dumps(records))
        result = self.tool(path, 'table.write')
        self.assertEqual(result.status, 'complete', result.limitations)
        self.assertEqual(result.measurements['json_encoded_columns'], ['case'])
        artifact = next(a for a in result.artifacts if a.relative_path.endswith('.parquet'))
        rows = pq.read_table(self.root / 'analysis' / artifact.relative_path).to_pylist()
        for row in rows:
            row['case'] = json.loads(row['case'])
        self.assertEqual(rows, records)

    def test_json_split_mapping_keeps_empty_splits(self):
        from agents.investigator.tools import read_table

        path = self.root / 'splits.json'
        path.write_text('{"train": ["001"], "dev": []}')
        self.assertEqual(dict(read_table(path).itertuples(index=False, name=None)),
                         {'train': ['001'], 'dev': []})

    def test_excel_sheets_are_independently_selectable(self):
        import pandas as pd
        path = self.root / 'patients.xlsx'
        with pd.ExcelWriter(path) as writer:
            pd.DataFrame({'id': [1, 2]}).to_excel(writer, sheet_name='patients', index=False)
            pd.DataFrame({'value': [4, 5, 6]}).to_excel(writer, sheet_name='visits', index=False)
        for sheet, count in [('patients', 2), ('visits', 3)]:
            result = self.tool(path, 'table.inspect', {'sheet': sheet})
            self.assertEqual(result.measurements['row_count'], count)
            self.assertEqual(result.parameters['sheet'], sheet)

    def test_excel_formulas_report_cached_value_limitations(self):
        from openpyxl import Workbook
        path = self.root / 'formulas.xlsx'
        book = Workbook()
        book.active.append(['value'])
        book.active.append(['=1+1'])
        book.save(path)
        result = self.tool(path, 'table.inspect')
        self.assertEqual(result.status, 'partial')
        self.assertEqual(result.measurements['formula_cell_count'], 1)
        self.assertTrue(any('cached' in limitation for limitation in result.limitations))

    def test_png_jpeg_and_tiff_frames(self):
        from PIL import Image
        for extension in ('png', 'jpg', 'tiff'):
            with self.subTest(format=extension):
                path = self.root / ('image.' + extension)
                image = Image.new('L', (3, 2), color=10)
                if extension == 'tiff':
                    image.save(path, save_all=True, append_images=[Image.new('L', (3, 2), 30)])
                else:
                    image.save(path)
                result = self.tool(path, 'image.inspect')
                self.assertEqual(result.status, 'complete')
                self.assertEqual(result.measurements['width'], 3)
                self.assertEqual(result.measurements['height'], 2)
                self.assertEqual(result.measurements['frame_count'], 2 if extension == 'tiff' else 1)
                self.assertEqual(result.measurements['frames'][0]['min'], 10)
                if extension == 'tiff':
                    self.assertEqual(result.measurements['frames'][1]['max'], 30)

    def test_embedded_ome_pixel_sizes_and_generic_dpi(self):
        from PIL import Image, TiffImagePlugin

        image = Image.new('L', (3, 2))
        tags = TiffImagePlugin.ImageFileDirectory_v2()
        tags[270] = ('<OME><Image><Pixels SizeX="3" SizeY="2" '
                     'PhysicalSizeX="500" PhysicalSizeXUnit="nm" PhysicalSizeY="0.25">'
                     '</Pixels></Image></OME>')
        tiff = self.root / 'calibrated.tif'
        image.save(tiff, tiffinfo=tags)
        result = self.tool(tiff, 'image.inspect')
        horizontal = result.measurements['calibration']['x']['readings'][0]
        self.assertEqual(horizontal['value'], 0.5)
        self.assertEqual(horizontal['source']['fields']['ImageDescription/OME/Image/Pixels/@PhysicalSizeX'], '500')
        self.assertEqual(result.measurements['calibration']['y']['readings'][0]['value'], 0.25)

        png = self.root / 'print.png'
        image.save(png, dpi=(300, 600))
        result = self.tool(png, 'image.inspect')
        self.assertTrue(all(axis['status'] == 'unknown' for axis in result.measurements['calibration'].values()))

    def test_corrupt_images_and_documents_fail(self):
        for extension, tool in [('png', 'image.inspect'), ('pdf', 'document.extract'),
                                ('docx', 'document.extract'), ('xlsx', 'table.inspect')]:
            with self.subTest(format=extension):
                path = self.root / ('corrupt.' + extension)
                path.write_bytes(b'not a valid file')
                result = self.tool(path, tool)
                self.assertEqual(result.status, 'failed')
                self.assertTrue(result.limitations)

    def test_docx_extraction_retains_paragraph_references(self):
        from docx import Document
        path = self.root / 'notes.docx'
        doc = Document()
        doc.add_heading('Study', 1)
        doc.add_paragraph('Two patients.')
        doc.save(path)
        result = self.tool(path, 'document.extract')
        self.assertEqual(result.status, 'complete')
        self.assertIn('Two patients.', result.measurements['sections'][1]['text'])
        self.assertEqual(result.measurements['sections'][1]['reference'], 'paragraph:2')

    def test_image_only_pdf_reports_no_ocr(self):
        from pypdf import PdfWriter
        path = self.root / 'scan.pdf'
        writer = PdfWriter()
        writer.add_blank_page(width=100, height=100)
        with path.open('wb') as handle:
            writer.write(handle)
        result = self.tool(path, 'document.extract')
        self.assertEqual(result.status, 'partial')
        self.assertEqual(result.measurements['character_count'], 0)
        self.assertTrue(any('OCR' in item for item in result.limitations))

    def test_bounded_sampling_reports_partial_coverage(self):
        path = self.root / 'large.csv'
        path.write_text('id\n1\n2\n3\n4\n')
        result = self.tool(path, 'table.sample', {'rows': 2, 'seed': 7})
        self.assertEqual(result.coverage.mode, 'sample')
        self.assertEqual((result.coverage.examined, result.coverage.total), (2, 4))
        self.assertEqual(result.coverage.seed, 7)

    def test_validated_conversion_refuses_loss(self):
        path = self.root / 'values.csv'
        path.write_text('value\n1.5\n2\n')
        result = self.tool(path, 'table.transform', {'operations': [
            {'operation': 'convert_type', 'column': 'value', 'dtype': 'int64'}]})
        self.assertEqual(result.status, 'failed')
        self.assertFalse(result.artifacts)
        import pandas as pd
        precise = self.root / 'precise.parquet'
        pd.DataFrame({'value': [9007199254740993]}, dtype='int64').to_parquet(precise, index=False)
        measured = self.tool(precise, 'table.inspect')
        self.assertEqual(measured.measurements['columns']['value']['distribution']['min'], 9007199254740993)
        result = self.tool(precise, 'table.transform', {'operations': [
            {'operation': 'convert_type', 'column': 'value', 'dtype': 'float64'}]})
        self.assertEqual(result.status, 'failed')
        self.assertFalse(result.artifacts)

    def test_text_pdf_keeps_page_reference(self):
        path = self.root / 'notes.pdf'
        content = b'BT /F1 12 Tf 10 10 Td (Two patients.) Tj ET'
        objects = [b'<< /Type /Catalog /Pages 2 0 R >>',
            b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
            b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>',
            b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
            b'<< /Length ' + str(len(content)).encode() + b' >>\nstream\n' + content + b'\nendstream']
        data = bytearray(b'%PDF-1.4\n')
        offsets = [0]
        for index, value in enumerate(objects, 1):
            offsets.append(len(data))
            data.extend(str(index).encode() + b' 0 obj\n' + value + b'\nendobj\n')
        start = len(data)
        data.extend(b'xref\n0 6\n0000000000 65535 f \n')
        for offset in offsets[1:]:
            data.extend(f'{offset:010d} 00000 n \n'.encode())
        data.extend(f'trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n'.encode())
        path.write_bytes(data)
        result = self.tool(path, 'document.extract')
        self.assertEqual(result.measurements['sections'], [{'reference': 'page:1', 'text': 'Two patients.'}])
        self.assertEqual(result.measurements['character_count'], 13)

    def test_distribution_plot_and_preview_are_real_artifacts(self):
        from PIL import Image
        path = self.root / 'values.csv'
        path.write_text('value\n20\n30\n\n')
        result = self.tool(path, 'table.inspect')
        self.assertEqual(result.measurements['row_count'], 3)
        stats = result.measurements['columns']['value']['numeric_parse_distribution']
        self.assertEqual((stats['min'], stats['max'], stats['mean']), (20, 30, 25))
        plotted = self.tool(path, 'table.plot', {'column': 'value', 'bins': 2})
        self.assertEqual(plotted.status, 'complete', plotted.limitations)
        image_path = self.root / 'wide.png'
        Image.new('RGB', (1000, 200), 'red').save(image_path)
        preview = self.tool(image_path, 'image.preview')
        self.assertEqual(preview.status, 'complete')
        for result in (plotted, preview):
            artifact = next(a for a in result.artifacts if a.media_type == 'image/png')
            with Image.open(self.root / 'analysis' / artifact.relative_path) as image:
                image.verify()
        artifact = next(a for a in preview.artifacts if a.media_type == 'image/png')
        with Image.open(self.root / 'analysis' / artifact.relative_path) as image:
            self.assertEqual(image.size, (512, 102))


if __name__ == '__main__':
    unittest.main()
