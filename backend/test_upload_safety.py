import ast
import asyncio
import hashlib
import unittest
from pathlib import Path
import tempfile
from typing import Optional


class FakeHTTPException(Exception):
    def __init__(self, status_code, detail):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class FakeObjectId:
    next_value = 0

    def __new__(cls):
        cls.next_value += 1
        return f"candidate-{cls.next_value}"


class FakeStoredObject:
    def __init__(self, key):
        self.key = key
        self.backend = "fake"
        self.url = None


class FakeObjectStorage:
    """Stands in for CANDIDATE_CV_STORAGE and records the order of calls."""

    def __init__(self, events, put_failure=None):
        self.events = events
        self.put_failure = put_failure

    async def put_bytes(self, key, contents, *, content_type=None):
        self.events.append(("put", key, contents))
        if self.put_failure:
            raise self.put_failure
        return FakeStoredObject(key)

    async def delete(self, key, *, backend=None):
        self.events.append(("delete", key, backend))


class FakeCandidatesCollection:
    def __init__(self, events, failure=None):
        self.events = events
        self.failure = failure
        self.inserted = None

    async def insert_one(self, document):
        self.events.append("insert")
        if self.failure:
            raise self.failure
        self.inserted = document


def load_upload_helpers(namespace):
    namespace.setdefault("UploadFile", object)
    namespace.setdefault("hashlib", hashlib)
    namespace.setdefault("tempfile", tempfile)
    source_path = Path(__file__).with_name("main.py")
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    wanted = {
        "validate_upload_extension",
        "save_uploaded_file_to_temp",
        "_remove_file_best_effort",
        "persist_candidate_with_original_cv",
    }
    nodes = [
        node
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in wanted
    ]
    module = ast.Module(body=nodes, type_ignores=[])
    ast.fix_missing_locations(module)
    exec(compile(module, str(source_path), "exec"), namespace)
    return namespace


class UploadSafetyTests(unittest.TestCase):
    def test_validation_accepts_pdf_and_docx_and_rejects_other_types(self):
        helpers = load_upload_helpers({
            "Path": Path,
            "Optional": Optional,
            "HTTPException": FakeHTTPException,
            "ObjectId": FakeObjectId,
        })
        validate = helpers["validate_upload_extension"]

        self.assertEqual(validate("candidate.PDF"), ".pdf")
        self.assertEqual(validate("candidate.docx"), ".docx")
        with self.assertRaises(FakeHTTPException) as raised:
            validate("candidate.txt")
        self.assertEqual(raised.exception.status_code, 415)

    def test_temp_copy_reads_once_and_preserves_valid_upload_bytes(self):
        helpers = load_upload_helpers({
            "Path": Path,
            "Optional": Optional,
            "HTTPException": FakeHTTPException,
            "ObjectId": FakeObjectId,
            "hashlib": hashlib,
            "tempfile": tempfile,
            "UploadFile": object,
        })

        class FakeUpload:
            filename = "candidate.PDF"
            read_count = 0

            async def read(self):
                self.read_count += 1
                return b"exact-original-bytes"

        upload = FakeUpload()
        tmp_path, content_hash, original_bytes = asyncio.run(
            helpers["save_uploaded_file_to_temp"](upload)
        )
        try:
            self.assertEqual(upload.read_count, 1)
            self.assertEqual(Path(tmp_path).suffix, ".pdf")
            self.assertEqual(Path(tmp_path).read_bytes(), b"exact-original-bytes")
            self.assertEqual(original_bytes, b"exact-original-bytes")
            self.assertEqual(
                content_hash,
                hashlib.md5(b"exact-original-bytes").hexdigest(),
            )
        finally:
            Path(tmp_path).unlink(missing_ok=True)

    def _helpers_for(self, storage, collection):
        return load_upload_helpers({
            "Path": Path,
            "Optional": Optional,
            "HTTPException": FakeHTTPException,
            "ObjectId": FakeObjectId,
            "candidate_cv_storage_key": lambda candidate_id, _filename: f"media/candidates/{candidate_id}/original.pdf",
            "candidate_cv_content_type": lambda _filename: "application/pdf",
            "CANDIDATE_CV_STORAGE": storage,
            "candidates_collection": collection,
        })

    def test_storage_failure_happens_before_candidate_insert(self):
        events = []
        storage = FakeObjectStorage(events, put_failure=OSError("disk full"))
        collection = FakeCandidatesCollection(events)
        persist = self._helpers_for(storage, collection)["persist_candidate_with_original_cv"]

        with self.assertRaises(FakeHTTPException) as raised:
            asyncio.run(persist({"name": "Candidate"}, b"original", "candidate.pdf"))

        self.assertEqual(raised.exception.status_code, 500)
        self.assertNotIn("insert", events)

    def test_insert_failure_removes_previously_stored_original(self):
        events = []
        storage = FakeObjectStorage(events)
        collection = FakeCandidatesCollection(events, failure=RuntimeError("database unavailable"))
        persist = self._helpers_for(storage, collection)["persist_candidate_with_original_cv"]

        with self.assertRaises(RuntimeError):
            asyncio.run(persist({"name": "Candidate"}, b"original", "candidate.pdf"))

        self.assertEqual(events[0][:1] + events[0][2:], ("put", b"original"))
        self.assertEqual(events[1], "insert")
        self.assertEqual(events[-1], ("delete", events[0][1], "fake"))

    def test_success_inserts_candidate_with_original_reference(self):
        events = []
        storage = FakeObjectStorage(events)
        collection = FakeCandidatesCollection(events)
        persist = self._helpers_for(storage, collection)["persist_candidate_with_original_cv"]

        candidate_id = asyncio.run(
            persist({"name": "Candidate"}, b"original", "candidate.pdf")
        )

        expected_key = f"media/candidates/{candidate_id}/original.pdf"
        self.assertEqual(events, [("put", expected_key, b"original"), "insert"])
        self.assertEqual(collection.inserted["_id"], candidate_id)
        self.assertEqual(collection.inserted["original_cv_storage_key"], expected_key)
        self.assertEqual(collection.inserted["original_cv_storage_backend"], "fake")


if __name__ == "__main__":
    unittest.main()
