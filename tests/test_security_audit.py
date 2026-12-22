import json, time, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import security_center

class SecurityAuditTests(unittest.TestCase):
    def test_cached_debian_report_uses_verified_data_store(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)
            sample=dict(at=int(time.time()),suite='trixie',matched=1,total=2,hits=[['example','1','CVE-2026-1','low','2']])
            (path/'cve-report.json').write_text(json.dumps(sample))
            with patch.object(security_center.data_store,'directory',return_value=path):
                cache,error=security_center.cached_feed()
                self.assertEqual(cache,sample)
                self.assertFalse(error)
                result=security_center.feed_summary(cache,error)
                self.assertEqual(result['status'],'current')
                self.assertEqual(result['potential_matches'],1)
                self.assertEqual(result['matched'],1)
                self.assertEqual(security_center.feed_status(cache,error)[0],'review')
    def test_unavailable_volume_never_falls_back_to_root(self):
        with patch.object(security_center.data_store,'directory',side_effect=ValueError('offline')):
            cache,error=security_center.cached_feed()
            self.assertFalse(cache)
            self.assertTrue(error)
            self.assertEqual(security_center.feed_summary(cache,error)['status'],'unavailable')
            self.assertEqual(security_center.feed_status(cache,error)[0],'unknown')
    def test_english_interface_and_theme_surfaces(self):
        root=Path(__file__).resolve().parent.parent
        html=(root/'web.html').read_text()
        section=html.split('<section id="page-security"',1)[1].split('</section>',1)[0]
        self.assertIn('Security Audit',section)
        self.assertIn('CVE Database',section)
        for text in [section,(root/'updates/updates.js').read_text(),(root/'updates/worker.py').read_text(),(root/'updates/__init__.py').read_text()]:
            self.assertNotRegex(text,r'[А-Яа-яЁё]')
        css=(root/'eagle/themes.css').read_text()
        self.assertIn('#networkConfig .net-head',css)
        self.assertIn('#page-security .maintenance-pane',css)
        js=(root/'eagle/workspaces.js').read_text()
        self.assertIn("'camera','storage','health','backup','security'",js)

    def test_webssh_uses_upstream_kali_dark_palette(self):
        root=Path(__file__).resolve().parent.parent
        js=(root/'webssh/terminal.js').read_text()
        css=(root/'webssh/terminal.css').read_text()
        self.assertIn("allowTransparency:true",js)
        self.assertIn("background:'#00000000',foreground:'#6cff82'",js)
        self.assertIn("green:'#58e86e'",js)
        self.assertIn("brightBlue:'#277fff'",js)
        self.assertIn("--linux-terminal-bg:rgba(35,37,46,.95);--linux-terminal-fg:#6cff82",css)

    def test_public_ssh_key_uses_terminal_material(self):
        root=Path(__file__).resolve().parent.parent
        css=(root/'webssh/terminal.css').read_text()
        self.assertRegex(css,r'#sshStage,#sshPublic\s*\{[^}]*background:var\(--linux-terminal-bg\)!important;color:var\(--linux-terminal-fg\)!important')

    def test_terminal_resize_and_responsive_key_width(self):
        root=Path(__file__).resolve().parent.parent
        css=(root/'webssh/terminal.css').read_text()
        js=(root/'webssh/terminal.js').read_text()
        self.assertRegex(css,r'#sshConsole\s*\{[^}]*resize:vertical')
        self.assertRegex(css,r'#sshPublic\s*\{[^}]*width:100%;height:47px')
        self.assertIn('max-height:var(--ssh-available-height',css)
        self.assertIn('function fitTerminalWindow()',js)
        self.assertIn("pane.querySelector('.ssh-footer')",js)
        self.assertIn("observer.observe(el('sshConsole'))",js)
