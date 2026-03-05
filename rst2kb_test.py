import http.server
import json
import os
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import cast, override

from rst2kb import discover_rst_files, preprocess_rst


class _MockOpenWebUIServer(socketserver.TCPServer):
    allow_reuse_address: bool = True
    upload_http_status: int
    call_log: list[dict[str, object]]
    status_poll_count: int
    last_upload_body: bytes | None

    def __init__(
        self,
        server_address: tuple[str, int],
        request_handler: type[http.server.BaseHTTPRequestHandler],
        upload_http_status: int,
    ) -> None:
        super().__init__(server_address, request_handler)
        self.upload_http_status = upload_http_status
        self.call_log = []
        self.status_poll_count = 0
        self.last_upload_body = None


class _MockOpenWebUIHandler(http.server.BaseHTTPRequestHandler):
    @override
    def log_message(self, format: str, *args: object) -> None:
        del format, args

    def _record_call(self, **entry: object) -> None:
        server = self.server
        if not isinstance(server, _MockOpenWebUIServer):
            raise RuntimeError("unexpected server type")
        call_entry = {"timestamp": time.monotonic(), **entry}
        server.call_log.append(call_entry)

    def _send_json(self, status_code: int, payload: dict[str, object]) -> None:
        encoded = json.dumps(payload).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        _ = self.wfile.write(encoded)

    def do_POST(self) -> None:
        content_length = int(self.headers.get("Content-Length", "0"))
        request_body = self.rfile.read(content_length)

        self._record_call(method="POST", path=self.path)

        if self.path == "/api/v1/files/":
            server = self.server
            if not isinstance(server, _MockOpenWebUIServer):
                raise RuntimeError("unexpected server type")
            server.last_upload_body = request_body

            if server.upload_http_status == 200:
                self._send_json(200, {"id": "file-123"})
                return

            self._send_json(server.upload_http_status, {"detail": "unauthorized"})
            return

        if self.path == "/api/v1/knowledge/kb-1/file/add":
            self._send_json(200, {"ok": True})
            return

        self._send_json(404, {"detail": "not found"})

    def do_GET(self) -> None:
        if self.path == "/api/v1/files/file-123/process/status":
            server = self.server
            if not isinstance(server, _MockOpenWebUIServer):
                raise RuntimeError("unexpected server type")

            server.status_poll_count += 1
            processing_status = (
                "pending" if server.status_poll_count <= 2 else "completed"
            )
            self._record_call(
                method="GET",
                path=self.path,
                processing_status=processing_status,
            )
            self._send_json(200, {"status": processing_status})
            return

        self._record_call(method="GET", path=self.path)
        self._send_json(404, {"detail": "not found"})


def _start_mock_server(
    upload_http_status: int = 200,
) -> tuple[_MockOpenWebUIServer, threading.Thread, str]:
    server = _MockOpenWebUIServer(
        ("127.0.0.1", 0),
        _MockOpenWebUIHandler,
        upload_http_status=upload_http_status,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    address = server.server_address
    host = str(address[0])
    port = int(address[1])
    base_url = f"http://{host}:{port}"
    return server, thread, base_url


class DiscoverRstFilesTest(unittest.TestCase):
    def test_ignores_build_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            source = Path(tmp_dir) / "source"
            (source / "_build").mkdir(parents=True)
            (source / "docs").mkdir(parents=True)
            _ = (source / "index.rst").write_text("Root\n", encoding="utf-8")
            _ = (source / "_build" / "generated.rst").write_text(
                "Generated\n", encoding="utf-8"
            )
            _ = (source / "docs" / "guide.rst").write_text("Guide\n", encoding="utf-8")

            discovered = discover_rst_files(str(source))

            self.assertEqual(discovered, ["docs/guide.rst", "index.rst"])


class PreprocessRstTest(unittest.TestCase):
    def test_removes_toctree_block(self) -> None:
        text = "\n".join(
            [
                "Before",
                ".. toctree::",
                "   :maxdepth: 2",
                "",
                "   section-a",
                "   section-b",
                "",
                "After",
            ]
        )

        processed, warnings = preprocess_rst(
            text=text,
            current_file="/tmp/current.rst",
            source_root="/tmp",
        )

        self.assertEqual(warnings, [])
        self.assertEqual(processed, "Before\nAfter")

    def test_inlines_include_within_source_root(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            current_file = root / "doc.rst"
            include_file = root / "parts" / "snippet.rst"
            include_file.parent.mkdir(parents=True, exist_ok=True)

            _ = current_file.write_text(
                "Header\n\n.. include:: parts/snippet.rst\n\nFooter\n"
            )
            _ = include_file.write_text("Included line\n")

            processed, warnings = preprocess_rst(
                text=current_file.read_text(),
                current_file=current_file,
                source_root=root,
            )

            self.assertEqual(warnings, [])
            self.assertEqual(processed, "Header\n\nIncluded line\nFooter")

    def test_inlines_literalinclude_as_code_block(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            current_file = root / "doc.rst"
            script_file = root / "scripts" / "example.sh"
            script_file.parent.mkdir(parents=True, exist_ok=True)

            _ = current_file.write_text(
                "\n".join(
                    [
                        ".. literalinclude:: scripts/example.sh",
                        "   :language: bash",
                        "   :linenos:",
                    ]
                )
            )
            _ = script_file.write_text("echo one\necho two\n")

            processed, warnings = preprocess_rst(
                text=current_file.read_text(),
                current_file=current_file,
                source_root=root,
            )

            self.assertEqual(warnings, [])
            self.assertEqual(
                processed,
                "\n".join(
                    [
                        ".. code-block:: bash",
                        "",
                        "   echo one",
                        "   echo two",
                    ]
                ),
            )

    def test_blocks_include_outside_source_root(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp = Path(tmp_dir)
            root = tmp / "source"
            root.mkdir()
            current_file = root / "doc.rst"
            outside_file = tmp / "outside.rst"

            _ = current_file.write_text(".. include:: ../outside.rst\n")
            _ = outside_file.write_text("do not read\n")

            processed, warnings = preprocess_rst(
                text=current_file.read_text(),
                current_file=current_file,
                source_root=root,
            )

            self.assertIn(
                "[include blocked outside source_root: ../outside.rst]", processed
            )
            self.assertTrue(
                any(
                    "include blocked outside source_root" in warning
                    for warning in warnings
                )
            )

    def test_missing_include_returns_placeholder_and_warning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            current_file = root / "doc.rst"
            _ = current_file.write_text(".. include:: does-not-exist.rst\n")

            processed, warnings = preprocess_rst(
                text=current_file.read_text(),
                current_file=current_file,
                source_root=root,
            )

            self.assertEqual(processed, "[include missing: does-not-exist.rst]")
            self.assertTrue(
                any("include file not found" in warning for warning in warnings)
            )

    def test_include_recursion_depth_limit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            current_file = root / "root.rst"
            _ = current_file.write_text(".. include:: level_1.rst\n")

            for level in range(1, 12):
                path = root / f"level_{level}.rst"
                if level < 11:
                    _ = path.write_text(f".. include:: level_{level + 1}.rst\n")
                else:
                    _ = path.write_text("deep content\n")

            processed, warnings = preprocess_rst(
                text=current_file.read_text(),
                current_file=current_file,
                source_root=root,
            )

            self.assertIn(
                "[include skipped: recursion depth limit reached for level_11.rst]",
                processed,
            )
            self.assertTrue(
                any(
                    "include depth limit (10) reached" in warning
                    for warning in warnings
                )
            )


class UploadWorkflowTest(unittest.TestCase):
    def _write_minimal_export_output(
        self, output_dir: Path, txt_rel: str = "docs/sample.txt"
    ) -> None:
        manifest = {
            "files": [
                {
                    "source_rel": "docs/sample.rst",
                    "txt_rel": txt_rel,
                }
            ]
        }
        txt_path = output_dir / "txt" / txt_rel
        txt_path.parent.mkdir(parents=True, exist_ok=True)
        _ = txt_path.write_text("hello from test\n", encoding="utf-8")
        _ = (output_dir / "manifest.json").write_text(
            json.dumps(manifest), encoding="utf-8"
        )

    def _run_upload(
        self, output_dir: Path, base_url: str, extra_args: list[str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        command = [
            sys.executable,
            str(Path(__file__).with_name("rst2kb.py")),
            "upload",
            "--output",
            str(output_dir),
            "--openwebui-url",
            base_url,
            "--knowledge-id",
            "kb-1",
            "--poll-interval",
            "0.01",
            "--poll-timeout",
            "2",
        ]
        if extra_args:
            command.extend(extra_args)
        env = os.environ.copy()
        env["OPENWEBUI_API_KEY"] = "test-token"
        return subprocess.run(
            command,
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )

    def test_upload_waits_for_completion_before_attach(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            output_dir = Path(tmp_dir)
            self._write_minimal_export_output(output_dir)
            server, thread, base_url = _start_mock_server(upload_http_status=200)
            try:
                result = self._run_upload(output_dir, base_url)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

            self.assertEqual(result.returncode, 0, msg=result.stderr)
            report_data_obj = cast(
                object,
                json.loads((output_dir / "upload_report.json").read_text()),
            )
            self.assertIsInstance(report_data_obj, dict)
            report_data = cast(dict[str, object], report_data_obj)
            self.assertEqual(report_data["summary"], {"attached": 1, "failed": 0})

            call_sequence = [
                (str(entry["method"]), str(entry["path"])) for entry in server.call_log
            ]
            self.assertEqual(
                call_sequence,
                [
                    ("POST", "/api/v1/files/"),
                    ("GET", "/api/v1/files/file-123/process/status"),
                    ("GET", "/api/v1/files/file-123/process/status"),
                    ("GET", "/api/v1/files/file-123/process/status"),
                    ("POST", "/api/v1/knowledge/kb-1/file/add"),
                ],
            )

            statuses = [
                str(entry["processing_status"])
                for entry in server.call_log
                if "processing_status" in entry
            ]
            self.assertEqual(statuses, ["pending", "pending", "completed"])

    def test_upload_failure_writes_report_and_exits_nonzero(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            output_dir = Path(tmp_dir)
            self._write_minimal_export_output(output_dir)
            server, thread, base_url = _start_mock_server(upload_http_status=401)
            try:
                result = self._run_upload(output_dir, base_url)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

            self.assertNotEqual(result.returncode, 0)

            report_path = output_dir / "upload_report.json"
            self.assertTrue(report_path.exists())
            report_data_obj = cast(object, json.loads(report_path.read_text()))
            self.assertIsInstance(report_data_obj, dict)
            report_data = cast(dict[str, object], report_data_obj)
            self.assertEqual(report_data["summary"], {"attached": 0, "failed": 1})
            report_files = cast(list[dict[str, object]], report_data["files"])
            self.assertEqual(report_files[0]["upload_http_status"], 401)

            attach_calls = [
                entry
                for entry in server.call_log
                if str(entry["path"]) == "/api/v1/knowledge/kb-1/file/add"
            ]
            self.assertEqual(attach_calls, [])

    def test_upload_missing_text_file_error_uses_txt_rel_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            output_dir = Path(tmp_dir)
            txt_rel = "docs/missing.txt"
            manifest = {
                "files": [
                    {
                        "source_rel": "docs/sample.rst",
                        "txt_rel": txt_rel,
                    }
                ]
            }
            _ = (output_dir / "manifest.json").write_text(
                json.dumps(manifest), encoding="utf-8"
            )
            server, thread, base_url = _start_mock_server(upload_http_status=200)
            try:
                result = self._run_upload(output_dir, base_url)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

            self.assertNotEqual(result.returncode, 0)
            report_data = cast(
                dict[str, object],
                json.loads((output_dir / "upload_report.json").read_text()),
            )
            report_files = cast(list[dict[str, object]], report_data["files"])
            error_text = str(report_files[0].get("error", ""))
            self.assertIn("text file not found for txt_rel", error_text)
            self.assertIn(txt_rel, error_text)
            self.assertNotIn(str(output_dir), error_text)

    def test_upload_sanitizes_multipart_filename(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            output_dir = Path(tmp_dir)
            txt_rel = 'docs/evil"\r\nname.txt'
            expected_filename = "evilname.txt"

            try:
                self._write_minimal_export_output(output_dir, txt_rel=txt_rel)
            except OSError:
                txt_rel = 'docs/"'
                expected_filename = "document.txt"
                self._write_minimal_export_output(output_dir, txt_rel=txt_rel)

            server, thread, base_url = _start_mock_server(upload_http_status=200)
            try:
                result = self._run_upload(output_dir, base_url)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

            self.assertEqual(result.returncode, 0, msg=result.stderr)
            self.assertIsNotNone(server.last_upload_body)
            upload_body = cast(bytes, server.last_upload_body)
            marker = b'Content-Disposition: form-data; name="file"; filename="'
            header_start = upload_body.find(marker)
            self.assertNotEqual(header_start, -1)

            filename_start = header_start + len(marker)
            filename_end = upload_body.find(b'"', filename_start)
            self.assertNotEqual(filename_end, -1)
            header_line_end = upload_body.find(b"\r\n", header_start)
            self.assertNotEqual(header_line_end, -1)

            filename_value = upload_body[filename_start:filename_end].decode("utf-8")
            self.assertNotIn("\r", filename_value)
            self.assertNotIn("\n", filename_value)
            self.assertNotIn('"', filename_value)
            self.assertEqual(filename_value, expected_filename)

            header_line = upload_body[header_start:header_line_end].decode("utf-8")
            self.assertIn(f'filename="{expected_filename}"', header_line)

    def test_upload_rejects_txt_rel_outside_txt_root(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            output_dir = Path(tmp_dir)
            self._write_minimal_export_output(output_dir, txt_rel="../outside.txt")
            server, thread, base_url = _start_mock_server(upload_http_status=200)
            try:
                result = self._run_upload(output_dir, base_url)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

            self.assertNotEqual(result.returncode, 0)

            report_path = output_dir / "upload_report.json"
            self.assertTrue(report_path.exists())
            report_data = cast(dict[str, object], json.loads(report_path.read_text()))
            report_files = cast(list[dict[str, object]], report_data["files"])
            self.assertIn(
                "txt_rel resolves outside txt root",
                str(report_files[0].get("error", "")),
            )

            self.assertEqual(len(server.call_log), 0)

    def test_upload_skips_manifest_errored_entries(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            output_dir = Path(tmp_dir)
            manifest = {
                "files": [
                    {
                        "source_rel": "docs/error_file.rst",
                        "txt_rel": "docs/error_file.txt",
                        "error": "conversion failed",
                    },
                    {
                        "source_rel": "docs/good_file.rst",
                        "txt_rel": "docs/good_file.txt",
                    },
                ]
            }
            txt_root = output_dir / "txt"
            error_txt = txt_root / "docs" / "error_file.txt"
            error_txt.parent.mkdir(parents=True, exist_ok=True)
            _ = error_txt.write_text("error content\n", encoding="utf-8")
            good_txt = txt_root / "docs" / "good_file.txt"
            good_txt.parent.mkdir(parents=True, exist_ok=True)
            _ = good_txt.write_text("good content\n", encoding="utf-8")
            _ = (output_dir / "manifest.json").write_text(
                json.dumps(manifest), encoding="utf-8"
            )

            server, thread, base_url = _start_mock_server(upload_http_status=200)
            try:
                result = self._run_upload(output_dir, base_url)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

            self.assertEqual(result.returncode, 0, msg=result.stderr)
            report_data = cast(
                dict[str, object],
                json.loads((output_dir / "upload_report.json").read_text()),
            )
            self.assertEqual(report_data["summary"], {"attached": 1, "failed": 0})

            attach_calls = [
                entry
                for entry in server.call_log
                if str(entry["path"]) == "/api/v1/knowledge/kb-1/file/add"
            ]
            self.assertEqual(len(attach_calls), 1)
            report_files = cast(list[dict[str, object]], report_data["files"])
            self.assertEqual(len(report_files), 2)
            error_entry = next(
                f for f in report_files if f.get("txt_rel") == "docs/error_file.txt"
            )
            self.assertEqual(error_entry["status"], "skipped")
            good_entry = next(
                f for f in report_files if f.get("txt_rel") == "docs/good_file.txt"
            )
            self.assertEqual(good_entry["status"], "ok")

    def test_upload_skips_empty_text_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            output_dir = Path(tmp_dir)
            txt_rel = "docs/empty.txt"
            manifest = {
                "files": [
                    {
                        "source_rel": "docs/empty.rst",
                        "txt_rel": txt_rel,
                    }
                ]
            }

            txt_path = output_dir / "txt" / txt_rel
            txt_path.parent.mkdir(parents=True, exist_ok=True)
            _ = txt_path.write_text("", encoding="utf-8")
            _ = (output_dir / "manifest.json").write_text(
                json.dumps(manifest), encoding="utf-8"
            )

            server, thread, base_url = _start_mock_server(upload_http_status=200)
            try:
                result = self._run_upload(output_dir, base_url)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

            self.assertEqual(result.returncode, 0, msg=result.stderr)
            self.assertEqual(server.call_log, [])

            report_data = cast(
                dict[str, object],
                json.loads((output_dir / "upload_report.json").read_text()),
            )
            self.assertEqual(report_data["summary"], {"attached": 0, "failed": 0})
            report_files = cast(list[dict[str, object]], report_data["files"])
            self.assertEqual(report_files[0]["status"], "skipped")
            self.assertEqual(report_files[0]["error"], "empty text content")

    def test_upload_skips_duplicate_content_in_batch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            output_dir = Path(tmp_dir)
            manifest = {
                "files": [
                    {
                        "source_rel": "docs/one.rst",
                        "txt_rel": "docs/one.txt",
                    },
                    {
                        "source_rel": "docs/two.rst",
                        "txt_rel": "docs/two.txt",
                    },
                ]
            }

            txt_root = output_dir / "txt" / "docs"
            txt_root.mkdir(parents=True, exist_ok=True)
            _ = (txt_root / "one.txt").write_text("same content\n", encoding="utf-8")
            _ = (txt_root / "two.txt").write_text("same content\n", encoding="utf-8")
            _ = (output_dir / "manifest.json").write_text(
                json.dumps(manifest), encoding="utf-8"
            )

            server, thread, base_url = _start_mock_server(upload_http_status=200)
            try:
                result = self._run_upload(output_dir, base_url)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

            self.assertEqual(result.returncode, 0, msg=result.stderr)

            call_sequence = [
                (str(entry["method"]), str(entry["path"])) for entry in server.call_log
            ]
            self.assertEqual(
                call_sequence,
                [
                    ("POST", "/api/v1/files/"),
                    ("GET", "/api/v1/files/file-123/process/status"),
                    ("GET", "/api/v1/files/file-123/process/status"),
                    ("GET", "/api/v1/files/file-123/process/status"),
                    ("POST", "/api/v1/knowledge/kb-1/file/add"),
                ],
            )

            report_data = cast(
                dict[str, object],
                json.loads((output_dir / "upload_report.json").read_text()),
            )
            self.assertEqual(report_data["summary"], {"attached": 1, "failed": 0})
            report_files = cast(list[dict[str, object]], report_data["files"])
            self.assertEqual(len(report_files), 2)
            ok_count = sum(1 for f in report_files if f.get("status") == "ok")
            skipped_count = sum(1 for f in report_files if f.get("status") == "skipped")
            self.assertEqual(ok_count, 1)
            self.assertEqual(skipped_count, 1)
            duplicate_entry = next(
                f for f in report_files if f.get("status") == "skipped"
            )
            self.assertIn(
                "duplicate content in upload batch", str(duplicate_entry["error"])
            )

    def test_upload_rejects_nonpositive_poll_args(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            output_dir = Path(tmp_dir)
            self._write_minimal_export_output(output_dir)
            server, thread, base_url = _start_mock_server(upload_http_status=200)
            try:
                result = self._run_upload(
                    output_dir, base_url, extra_args=["--poll-interval", "0"]
                )
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("--poll-interval must be greater than 0", result.stderr)

        with tempfile.TemporaryDirectory() as tmp_dir:
            output_dir = Path(tmp_dir)
            self._write_minimal_export_output(output_dir)
            server, thread, base_url = _start_mock_server(upload_http_status=200)
            try:
                result = self._run_upload(
                    output_dir, base_url, extra_args=["--poll-timeout", "0"]
                )
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("--poll-timeout must be greater than 0", result.stderr)


if __name__ == "__main__":
    _ = unittest.main()
