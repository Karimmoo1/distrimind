import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.agents.retailer.ingest import build_index, chunk_text, load_supported_documents
from app.agents.retailer.lookup import (
    LookupUnavailableError,
    BusinessDataRepository,
    order_lookup,
    price_lookup,
)
from app.agents.retailer.memory import InMemoryConversationMemory
from app.agents.retailer.rag import answer_question, retrieve_context


class FakeRepository:
    def get_product_price(self, product_id):
        return None


class FakeGroqClient:
    def __init__(self):
        self.chat = self
        self.completions = self

    def create(self, **kwargs):
        class Message:
            content = "This answer comes from the retrieved context."

        class Choice:
            message = Message()

        class Response:
            choices = [Choice()]

        return Response()


class RetailerIngestionTests(unittest.TestCase):
    def test_load_documents_and_chunk_text(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "guide.txt").write_text("A retailer policy.\n" * 20, encoding="utf-8")
            (root / "ignored.pdf").write_text("ignored", encoding="utf-8")

            documents = load_supported_documents(root)
            chunks = chunk_text(documents[0]["text"], chunk_size=80, overlap=10)

            self.assertEqual(len(documents), 1)
            self.assertGreater(len(chunks), 1)
            self.assertLessEqual(max(map(len, chunks)), 80)

    def test_empty_directory_is_handled(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            documents = load_supported_documents(temp_dir)
            self.assertEqual(documents, [])


class RetailerMemoryTests(unittest.TestCase):
    def test_memory_is_isolated_by_retailer_and_session(self):
        memory = InMemoryConversationMemory(max_messages=5)
        memory.add("session-a", "user", "hello", "retailer-a")
        memory.add("session-b", "user", "secret", "retailer-b")

        self.assertEqual(memory.get("session-a", "retailer-a")[0]["content"], "hello")
        self.assertEqual(memory.get("session-a", "retailer-b"), [])


class RetailerLookupTests(unittest.TestCase):
    def test_empty_result_is_distinguished_from_unavailable(self):
        result = price_lookup(FakeRepository(), "missing-sku")
        self.assertEqual(result["status"], "empty")

    def test_missing_adapter_lookup_is_unavailable(self):
        class MissingAdapter:
            def get_product_price(self, product_id):
                raise NotImplementedError

        with self.assertRaises(LookupUnavailableError):
            price_lookup(MissingAdapter(), "sku-1")


class RetailerRagTests(unittest.TestCase):
    def test_missing_api_key_is_clear_when_context_exists(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "policy.md").write_text("The return window is seven days.", encoding="utf-8")
            index_dir = Path(temp_dir) / "index"

            build_index(root, index_dir)
            with patch.dict(os.environ, {}, clear=True):
                with patch("app.agents.retailer.rag.retrieve_context") as retrieve:
                    retrieve.return_value = {
                        "context": [{"text": "seven days", "source": "policy.md", "chunk": 0}],
                        "sources": [{"source": "policy.md", "chunk": 0}],
                    }
                    with self.assertRaisesRegex(RuntimeError, "GROQ_API_KEY"):
                        answer_question("What is the return window?", index_dir=index_dir)

    def test_context_missing_returns_unavailable(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch("app.agents.retailer.rag.retrieve_context") as retrieve:
                retrieve.return_value = {"context": [], "sources": []}
                result = answer_question("Unknown policy", index_dir=temp_dir)
            self.assertIn("unavailable", result["answer"].lower())
            self.assertFalse(result["context_used"])

    def test_context_answer_uses_mock_groq_client(self):
        with patch("app.agents.retailer.rag.retrieve_context") as retrieve:
            retrieve.return_value = {
                "context": [{"text": "The policy is 7 days.", "source": "policy.md", "chunk": 0}],
                "sources": [{"source": "policy.md", "chunk": 0}],
            }
            result = answer_question(
                "How long is the policy?",
                groq_client=FakeGroqClient(),
            )
        self.assertTrue(result["context_used"])
        self.assertIn("retrieved context", result["answer"])

    def test_missing_index_is_clear(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with self.assertRaises(FileNotFoundError):
                retrieve_context("hello", index_dir=temp_dir)


if __name__ == "__main__":
    unittest.main()
