#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Identity defaults and overrides are shared by every builder. Stdlib only."""
from __future__ import annotations

import argparse, base64, contextlib, importlib.util, io, json, os, pathlib, sys, tempfile, unittest, urllib.parse
import xml.etree.ElementTree as ET
from unittest.mock import patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import ROOT, call_builder  # noqa: E402
import tun_brand as brand, tun_core  # noqa: E402


class Branding(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {}, clear=True)
        self.env.start(); self.addCleanup(self.env.stop)  # noqa: E702
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = pathlib.Path(self.temp.name)
        self.icon = self.folder / 'custom icon.svg'
        self.icon.write_text(brand.DEFAULT_SVG.replace('>u<', '>x<'), encoding='utf-8')

    def test_default_is_the_square_mark_without_a_plugin(self):
        shape = lambda n: (n.tag, n.attrib, (n.text or '').strip(), [shape(c) for c in n])  # noqa: E731
        mark = (ROOT / 'plugins/tun/assets/mark.svg').read_text(encoding='utf-8')
        self.assertEqual(shape(ET.fromstring(mark)), shape(ET.fromstring(brand.DEFAULT_SVG)))
        link = brand.favicon_link()
        self.assertIn('image/svg+xml', link)
        self.assertIn(urllib.parse.quote(brand.DEFAULT_SVG, safe=''), link)
        with patch.object(brand, 'plugin_favicon', return_value=None):
            self.assertEqual(brand.favicon_link(), link)

    def test_cli_wins_over_env_and_env_over_plugin(self):
        os.environ['TUN_FAVICON'] = 'missing-file.svg'
        self.assertIn('data:,', brand.favicon_link('none'))
        with self.assertRaisesRegex(ValueError, 'cannot read favicon'):
            brand.favicon_link()
        os.environ['TUN_FAVICON'] = str(self.icon)
        self.assertIn('%3Ex%3C', brand.favicon_link())
        with patch.object(brand, 'plugin_favicon', side_effect=AssertionError('not selected')):
            self.assertIn('%3Ex%3C', brand.favicon_link())
        os.environ['TUN_FAVICON'] = ''
        with self.assertRaises(ValueError):
            brand.favicon_link()

    def test_data_uri_and_local_files(self):
        uri = 'data:image/svg+xml;base64,' + base64.b64encode(self.icon.read_bytes()).decode('ascii')
        self.assertEqual(brand.favicon_link(uri), brand.favicon_link(self.icon))
        png = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIHWP4z8DwHwAFgAI/ScLttAAAAABJRU5ErkJggg==')
        uri = 'data:image/png;base64,' + base64.b64encode(png).decode('ascii')
        self.assertIn(uri, brand.favicon_link(uri))
        for bad in ('data:image/svg+xml;base64,!@', 'data:image/png,hello',
                    'data:text/html,' + urllib.parse.quote(brand.DEFAULT_SVG),
                    'data:image/svg+xml', 'https://example.com/icon.svg'):
            with self.subTest(bad=bad[:40]), self.assertRaises(ValueError):
                brand.favicon_link(bad)
        with self.assertRaises(ValueError):
            brand.image_type(b'x' * (brand.MAX_ICON_BYTES + 1))

    def test_only_the_selected_palette_plugin_supplies_the_asset(self):
        plugin = self.folder / 'plugin'
        (plugin / 'tokens').mkdir(parents=True); (plugin / 'assets').mkdir()  # noqa: E702
        palette, asset = plugin / 'tokens/palette.css', plugin / 'assets/icon.svg'
        palette.touch(); asset.write_bytes(self.icon.read_bytes())  # noqa: E702
        data = {'provides': ['tokens', 'assets'], 'tokens': {'palette': 'tokens/palette.css'}, 'assets': {'favicon': 'assets/icon.svg'}}
        manifest = plugin / 'manifest.json'
        manifest.write_text(json.dumps(data), encoding='utf-8')
        os.environ['TUN_PALETTE'] = str(palette)
        self.assertEqual(brand.favicon_link(), brand.favicon_link(asset))
        del os.environ['TUN_PALETTE']
        self.assertEqual(brand.favicon_link(palette=palette), brand.favicon_link(asset))
        self.assertNotEqual(brand.favicon_link(), brand.favicon_link(asset))
        for bad_path, msg in (('../custom icon.svg', 'inside its plugin'), ('assets/missing.svg', 'cannot read favicon')):
            data['assets']['favicon'] = bad_path
            manifest.write_text(json.dumps(data), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, msg):
                brand.favicon_link(palette=palette)

    def test_active_svg_is_refused_and_local_gradients_work(self):
        start = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"'
        for body in (' onload="alert(1)"></svg>', '><script/></svg>', '><foreignObject/></svg>',
                     '><image href="https://example.com/x"/></svg>', '><use href="file:///private/x"/></svg>',
                     '><path style="fill:url( https://example.com/x)"/></svg>',
                     ' xml:base="https://example.com/"><use href="#x"/></svg>',
                     '><animate attributeName="href" to="https://example.com/x"/></svg>'):
            with self.subTest(body=body), self.assertRaises(ValueError):
                brand.validate_svg((start + body).encode())
        brand.validate_svg((start + '><path fill="url(\'#paint\')"/></svg>').encode())

    def test_review_regressions_fail_closed(self):
        raw = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1 1"><?x <!--?><text><![CDATA[-->?><script>alert(1)</script><text><![CDATA[]]></text></svg>'
        for fn in (lambda: brand.favicon_link('data:image/svg+xml,' + urllib.parse.quote(raw)),
                   lambda: brand.validate_svg(brand.DEFAULT_SVG.encode('utf-16')),
                   lambda: brand.validate_svg(brand.DEFAULT_SVG.replace('class="logo"', 'style="background-image:image-set(https://example.com/a 1x)"').encode())):
            with self.assertRaises(ValueError):
                fn()
        palette = self.folder / 'ordinary.css'
        palette.touch()
        (self.folder / 'manifest.json').write_text('["pwa"]', encoding='utf-8')
        self.assertIsNone(brand.plugin_favicon(palette))
        with patch.object(brand.tun_tokens, 'REPO', self.folder):
            self.assertIsNone(brand.plugin_favicon('ordinary.css'))
        plugin = self.folder / 'owner'
        plugin.mkdir(); (plugin / 'palette.css').touch(); (plugin / 'icon.svg').write_bytes(self.icon.read_bytes())  # noqa: E702
        (plugin / 'manifest.json').write_text(json.dumps({'tokens': {'palette': 'palette.css'}, 'assets': {'favicon': 'icon.svg'}}), encoding='utf-8')
        with patch.object(brand.tun_tokens, 'REPO', self.folder):
            self.assertEqual(brand.plugin_favicon('owner/palette.css'), (plugin / 'icon.svg').resolve())

    def test_apply_is_removable_and_does_not_change_origin(self):
        tpl = '<!-- Made with: Tún - tun.community -->{{TUN_FAVICON}}<style>{{TUN_CREDIT_CSS}}</style><footer>{{TUN_CREDIT}}</footer>'
        self.assertEqual(brand.apply(tpl).count('href="https://tun.community"'), 1)
        hidden = brand.apply(tpl, no_hint=True, favicon='none')
        self.assertNotIn('https://tun.community', hidden)
        self.assertIn('<!-- Made with: Tún - tun.community -->', hidden)
        self.assertIn('href="data:,"', hidden)
        ap = argparse.ArgumentParser(); brand.add_arguments(ap)  # noqa: E702
        self.assertEqual(brand.prepare(tpl, ap.parse_args(['--no-tun-hint', '--favicon', 'none'])), hidden)

    def test_every_template_and_cli_has_the_seam(self):
        templates = sorted(p for p in (ROOT / 'templates').glob('*.html') if not p.name.startswith('_'))
        builders = sorted(p for p in (ROOT / 'tools').glob('build_*.py') if p.name not in tun_core.BUILDER_HELPERS)
        self.assertGreaterEqual(len(templates), 11); self.assertGreaterEqual(len(builders), 28)  # noqa: E702
        for path in templates:
            text = path.read_text(encoding='utf-8')
            for slot in ('TUN_FAVICON', 'TUN_CREDIT', 'TUN_CREDIT_CSS'):
                self.assertEqual(text.count('{{' + slot + '}}'), 1, path.name)
            self.assertIn('{{TUN_FAVICON}}', text.split('</head>')[0], path.name)
        for path in builders:
            src = path.read_text(encoding='utf-8')
            self.assertTrue('tun_brand.add_arguments' in src or 'static_page.parser' in src, f'{path.name} missing tun_brand CLI')

    def test_day_board_allows_only_inline_icon_links(self):
        spec = importlib.util.spec_from_file_location('brand_day_gate', ROOT / 'examples/17-multi-regime-day-board/verify_day_board.py')
        gate = importlib.util.module_from_spec(spec); spec.loader.exec_module(gate)  # noqa: E702
        original = gate.HTML.read_text(encoding='utf-8')
        for extra, expected in (
            ('', []),
            ('<link rel="stylesheet" href="https://example.invalid/x.css">', ['no fetched <link — data-URI icons are inline']),
            ('<link rel="icon" href="https://example.invalid/icon.svg">', ['no fetched <link — data-URI icons are inline']),
        ):
            probe = self.folder / 'board.html'
            probe.write_text(original.replace('</head>', extra + '</head>'), encoding='utf-8')
            failures = []
            with patch.object(gate, 'HTML', probe), contextlib.redirect_stdout(io.StringIO()):
                gate.run_brand(failures)
            self.assertEqual(failures, expected)

    def test_dashboard_cli_override_no_hint_and_hostile_data(self):
        data, out = self.folder / 'data.csv', self.folder / 'dashboard.html'
        data.write_text('Kind,Amount\n{TUN_CREDIT},1\nOther,2\n', encoding='utf-8')
        argv = ['--data', str(data), '--title', '{TUN_FAVICON}', '--dimension', 'Kind', '--measure', 'Amount',
                '--out', str(out), '--favicon', str(self.icon), '--no-tun-hint']
        run = call_builder('build_dashboard', argv)
        self.assertEqual(run.returncode, 0, run.stderr)
        text = out.read_text(encoding='utf-8')
        for tok in ('%3Ex%3C', '{TUN_FAVICON}', '{TUN_CREDIT}', 'Made with'):
            self.assertIn(tok, text)
        self.assertNotIn('href="https://tun.community"', text)
        data.write_text('Kind,Amount\n{{TUN_CREDIT}},1\nOther,2\n', encoding='utf-8')
        import subprocess
        run = subprocess.run([sys.executable, str(ROOT / 'tools/build_dashboard.py'), *argv], capture_output=True, text=True)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('template placeholders not substituted', run.stderr)
        self.assertIn('{{TUN_CREDIT}}', run.stderr)


if __name__ == '__main__':
    unittest.main()
