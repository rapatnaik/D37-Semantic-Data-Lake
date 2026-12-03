"""Exercise saved file and group profiles with real readers and local replay."""
from functools import partial
from io import BytesIO
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from agents.investigator.io import read_json
from agents.investigator.model import Limits
from agents.investigator.pipeline import run
from agents.investigator.replay import replay


def write_partial_pdf(path):
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    page = writer.add_blank_page(width=200, height=200)
    page[NameObject('/Resources')] = DictionaryObject({
        NameObject('/Font'): DictionaryObject({NameObject('/F1'): DictionaryObject({
            NameObject('/Type'): NameObject('/Font'),
            NameObject('/Subtype'): NameObject('/Type1'),
            NameObject('/BaseFont'): NameObject('/Helvetica'),
        })}),
    })
    stream = DecodedStreamObject()
    stream.set_data(b'BT /F1 12 Tf 10 10 Td (Blue heron survey.) Tj ET')
    page.replace_contents(stream)
    writer.add_blank_page(width=200, height=200)
    writer.write(path)


def local_execution(request, *, inventory, dataset_root, output_root, **kwargs):
    """Run the trusted replay program locally with the same aliased inputs."""
    inputs = output_root.parent / (output_root.name + '-inputs')
    inputs.mkdir()
    output_root.mkdir()
    for source in inventory.sources:
        if source.source_id in request.input_ids:
            path = dataset_root / source.relative_path
            shutil.copyfile(path, inputs / (source.source_id + path.suffix))
    code = request.code.replace("'/program/runtime'", repr(str(dataset_root / 'analysis/code/runtime')))
    code = code.replace("'/inputs'", repr(str(inputs))).replace("'/outputs'", repr(str(output_root)))
    code = code.replace("'/outputs/tool_result.json'", repr(str(output_root / 'tool_result.json')))
    subprocess.run([sys.executable, '-c', code], cwd=output_root, check=True, timeout=30)
    return {'status': 'complete'}


class ContentProfileAcceptance(unittest.TestCase):
    def test_saved_measurements_group_evidence_and_report(self):
        from PIL import Image, TiffImagePlugin

        with tempfile.TemporaryDirectory() as directory:
            temporary = Path(directory)
            root = temporary / 'data'
            masks = root / 'imaging/Masks'
            masks.mkdir(parents=True)
            image = Image.new('L', (2048, 8))
            image.save(masks / 'unknown_mask.tif')
            tags = TiffImagePlugin.ImageFileDirectory_v2()
            tags[270] = 'ImageJ=1.53c\nunit=micron\n'
            tags[282], tags[283], tags[296] = 2, 4, 1
            for name in ['calibrated_mask.tif', 'conflicting_mask.tif']:
                image.save(masks / name, tiffinfo=tags)
            doc_only = root / 'documented'
            doc_only.mkdir()
            image.save(doc_only / 'sample.png')
            calibration_quote = 'Masks/conflicting_mask.tif: X=750 nm/px, Y=0.25 µm/px'
            (masks.parent / 'guide.txt').write_text(calibration_quote + '\n', encoding='utf-8')
            (doc_only / 'guide.md').write_text('sample.png depicts an etched calibration grid.\nsample.png: horizontal=0.8 µm/px\n', encoding='utf-8')

            bulk = root / 'bulk'
            bulk.mkdir()
            image_specs = {}
            for index in range(20):
                channels = 1 if index % 2 else 3
                dimensions = (index + 5, index + 10)
                path = bulk / f'tile_{index:02d}.png'
                Image.new('L' if channels == 1 else 'RGB', dimensions).save(path)
                image_specs[path.relative_to(root).as_posix()] = (*dimensions, channels, path.stat().st_size)

            notes = root / 'notes'
            notes.mkdir()
            long_text = ('BEGINNING tidal migration\n' + 'field note\n' * 180
                         + 'MIDDLE salinity sample\n' + 'field note\n' * 180
                         + 'END estuary observations\n')
            (notes / 'a-long.md').write_text(long_text, encoding='utf-8')
            (notes / 'long.txt').write_text(long_text, encoding='utf-8')
            for name in ['b.md', 'c.md', 'd.md']:
                (notes / name).write_text('Coastal field notes.\n')
            write_partial_pdf(notes / 'survey.pdf')
            (root / 'blank.txt').write_text(' \n')

            def model_reply(request, **kwargs):
                wire = json.loads(json.loads(request.data)['messages'][-1]['content'])
                phase, context = wire['phase'], wire['context']
                if phase == 'investigate':
                    answer = {'actions': [], 'recommendations': []}
                elif phase == 'critique':
                    answer = {'judgment': 'Fixture review.', 'concerns': [], 'acceptable': True}
                else:
                    answer = {'components': []}
                    if context['content_tasks']:
                        component_ids = [c['component_id'] for c in context['inventory']['components']]
                        self.assertEqual(component_ids, list(context['content_tasks']))
                        self.assertEqual(len(component_ids), 1)
                    for component in context['inventory']['components']:
                        cid = component['component_id']
                        item = {'component_id': cid, 'measured_facts': [], 'documented_claims': [],
                                'hypotheses': [], 'column_descriptions': []}
                        task = context['content_tasks'].get(cid)
                        if task and task['evidence']:
                            evidence = task['evidence']
                            citations = [int(i) for i, clue in evidence.items()
                                         if clue['path'] in {'notes/a-long.md', 'notes/long.txt'}]
                            if citations:
                                subject = 'tidal migration, salinity, and estuary observations.'
                                summary = f"Field notes in {task['format'].upper()} on {subject}"
                            elif task['group'] == 'imaging/Masks':
                                summary = 'These are TIFF masks. The tissue or structure is unknown.'
                            elif task['group'] == 'documented' and task['kind'] == 'image.inspect':
                                summary = 'The image depicts an etched calibration grid.'
                                citations = [int(i) for i, clue in evidence.items()
                                             if 'depicts an etched calibration grid' in clue['quote']]
                            elif task['group'] == 'bulk':
                                summary = 'The filenames identify image tiles. The subject is unknown.'
                            elif task['format'] == 'pdf':
                                summary = 'The readable page describes a blue heron survey.'
                            else:
                                summary = 'The extracted text contains a calibration record.'
                            item.update(hypotheses=[summary], content_evidence=citations or [1])
                        answer['components'].append(item)
                return BytesIO(json.dumps({'choices': [{'message': {'content': json.dumps(answer)}}]}).encode())

            with (patch.dict('os.environ', {'NRP_KEY': 'fixture-key'}),
                  patch('agents.investigator.model.urlopen', side_effect=model_reply),
                  patch('agents.investigator.pipeline.prerequisites', return_value=('fixture-runtime', None)),
                  patch('agents.investigator.pipeline.replay', partial(replay, output_root=temporary / 'replay')),
                  patch('agents.investigator.replay.execute', side_effect=local_execution)):
                manifest = run(root, limits=Limits(image_sample_size=3))

            analysis = root / 'analysis'
            self.assertEqual(manifest['status'], 'partial', read_json(analysis / 'evaluation/checks.json'))
            self.assertTrue(read_json(analysis / 'evaluation/reproduction.json')['passed'])
            self.assertTrue(read_json(analysis / 'evaluation/checks.json')['passed'])
            profiles = {p['dataset']: p['tool_result']['measurements']
                        for path in (analysis / 'metadata').glob('*.json') if (p := read_json(path))}
            calibrated = profiles['imaging/Masks/calibrated_mask.tif']
            self.assertEqual((calibrated['width'], calibrated['dimension_unit']), (2048, 'px'))
            self.assertEqual(calibrated['frames'][0]['dtype'], 'uint8')
            self.assertEqual(calibrated['calibration']['x']['readings'][0]['value'], 0.5)
            self.assertEqual(calibrated['calibration']['y']['readings'][0]['value'], 0.25)
            self.assertEqual(calibrated['calibration']['x']['readings'][0]['source']['fields']['XResolution'], '2/1')
            unknown = profiles['imaging/Masks/unknown_mask.tif']['calibration']
            self.assertEqual([axis['status'] for axis in unknown.values()], ['unknown', 'unknown'])
            doc_only = profiles['documented/sample.png']['calibration']
            self.assertEqual(doc_only['x']['readings'][0]['value'], 0.8)
            self.assertEqual(doc_only['y']['status'], 'unknown')
            conflict = profiles['imaging/Masks/conflicting_mask.tif']['calibration']
            self.assertEqual(conflict['x']['status'], 'conflict')
            self.assertEqual(conflict['y']['status'], 'known')
            self.assertEqual({r['value'] for r in conflict['x']['readings']}, {0.5, 0.75})
            documented = next(r['source'] for r in conflict['x']['readings'] if r['source']['kind'] == 'documentation')
            self.assertEqual((documented['reference'], documented['quote']), ('line:1', calibration_quote))

            pdf = profiles['notes/survey.pdf']
            self.assertEqual((pdf['word_count'], pdf['character_count']), (3, len('Blue heron survey.')))
            self.assertEqual(pdf['extraction_coverage'],
                             {'unit': 'pages', 'attempted': 3, 'total': 3, 'readable_references': ['page:2']})
            self.assertEqual(len(profiles['notes/a-long.md']['sections']), 1)
            self.assertEqual(profiles['notes/a-long.md']['character_count'], len(long_text))

            groups = read_json(analysis / 'content.json')
            bulk = next(g for g in groups if g['group'] == 'bulk')
            sample = bulk['image_sample']
            selected = sample['selected_paths']
            self.assertEqual((bulk['files_in_group'], sample['files_measured'], len(selected)), (20, 3, 3))
            self.assertEqual(set(selected), set(image_specs) & profiles.keys())
            for index, key in [(0, 'mean_width_px'), (1, 'mean_height_px'), (3, 'mean_file_size_bytes')]:
                self.assertAlmostEqual(sample[key], sum(image_specs[path][index] for path in selected) / 3)
            for channels in (1, 3):
                count = sum(image_specs[path][2] == channels for path in selected)
                self.assertEqual(sample['sample_channel_counts'].get(str(channels), 0), count)
            self.assertIn('3 measured from 3 selected of 20 files', (analysis / 'report.md').read_text())

            masks = next(g for g in groups if g['group'] == 'imaging/Masks')
            self.assertIn('unknown', masks['summary'])
            self.assertTrue(masks['citations'][0]['path'].endswith('_mask.tif'))
            markdown = next(g for g in groups if g['group'] == 'notes' and g['format'] == 'md')
            self.assertEqual((markdown['files_in_group'], markdown['files_contributed']), (4, 3))
            excerpts = markdown['examples'][0]['text_excerpts']
            self.assertEqual(len(excerpts), 3)
            previous_end = 0
            for marker, excerpt in zip(['BEGINNING', 'MIDDLE', 'END'], excerpts):
                start, end = excerpt['character_range']
                self.assertGreaterEqual(start, previous_end)
                self.assertEqual(excerpt['text'], long_text[start:end])
                self.assertIn(marker, excerpt['text'])
                self.assertTrue(excerpt['reference'].startswith('line:'))
                previous_end = end
            self.assertEqual(len(markdown['citations']), 3)
            text_group = next(g for g in groups if g['group'] == 'notes' and g['format'] == 'txt')
            self.assertEqual(text_group['examples'][0]['text_excerpts'], excerpts)
            self.assertEqual(next(g for g in groups if g['group'] == 'blank.txt')['files_contributed'], 0)

            report = (analysis / 'report.md').read_text()
            for text in ['2,048 px', 'pixel dtype uint8', '0.5 µm/px', '0.75 µm/px', '**Conflict**',
                         'XResolution=2/1', calibration_quote, 'Horizontal Unknown', 'Vertical Unknown',
                         '3 words, 18 characters', '1 of 3 pages yielded text (page 2)',
                         'MIDDLE salinity sample', 'END estuary observations',
                         '3 of 4 files supplied examples', 'No readable text was extracted',
                         '../imaging/Masks/calibrated_mask.tif', '../imaging/guide.txt',
                         'guide.md](../documented/guide.md), line:1–2',
                         'The image depicts an etched calibration grid.', 'survey.pdf), page:2']:
                self.assertIn(text, report)
            self.assertEqual(report.count(markdown['summary']), 1)
            self.assertEqual(report.count(masks['summary']), 1)
