# Knowledge base documents (synthetic)

> This file lives in `backend/`, **not** in `backend/knowledge/`, because the loader ingests every `.md` and `.txt` file it finds in the knowledge folder as a public FAQ document. Keep the knowledge folder to `.json` files only.

All documents here are **synthetic**: made up for the project. They are not real company policies. Say so in the report and demo.

## What is in this folder (91 short documents in 9 files)

| File | Documents | Visibility | Category |
|---|---|---|---|
| `product-catalog.json` | 11 | public | product |
| `pricing-policy.json` | 8 | public | policy |
| `promotion-policy.json` | 10 | public | policy |
| `returns-policy.json` | 9 | public | policy |
| `delivery-policy.json` | 9 | public | ordering |
| `account-and-payment-terms.json` | 10 | public | policy |
| `retailer-faq-en.json` | 15 | public | faq |
| `retailer-faq-ar.json` (Arabic) | 8 | public | faq |
| `internal-operating-rules.json` | 11 | **internal (managers only)** | other |

## Why JSON and not Markdown
The loader (`backend/app/rag/documents.py`) gives every `.md` or `.txt` file the category **faq** and the visibility **public**. An internal document saved as Markdown would be readable by everyone. JSON files set `category` and `visibility` correctly. Do not put internal documents in `.md` or `.txt` files unless the loader is changed to read a visibility header.

## Format of each entry
```json
{
  "id": "delivery-policy-small-order-fee",
  "title": "Delivery policy: Small-order fee",
  "text": "Delivery policy: Small-order fee. In Greater Cairo ...",
  "category": "ordering",
  "visibility": "public",
  "source": "knowledge://delivery-policy",
  "metadata": {"synthetic": "true", "document": "delivery-policy", "language": "en"}
}
```
- One entry = one short section (under 500 characters), so each becomes **one chunk** (the chunk size is 900 characters).
- The text starts with the document and section name, because only the text is embedded and the title is not.
- `visibility` must be `public` or `internal`. The value `retailer` also needs a `retailer_id`.
- `id` must be unique across all files.

## Consistency with the project
- The product catalog uses the 8 categories and 40 product names of the synthetic data generator.
- Delivery days cover the 12 cities in the synthetic data (Cairo, Giza, Alexandria, Mansoura, Tanta, Port Said, Suez, Ismailia, Assiut, Minya, Luxor, Aswan).
- The data has no retailer type, so the documents do not use types such as kiosk or supermarket.
- `internal-operating-rules.json` repeats the **default settings in `backend/app/core/config.py`** (margin 15%, discount cap 20%, forecast 30 days, lead time 7 days, 24-hour approvals, and so on). If you change a setting, change this document too.
- Prices, stock, and order status are **not** in these documents. They come from the database tools.

## How to ingest
From `backend/`, with Qdrant running:
```
python -m scripts.seed_knowledge_base --documents-dir ./knowledge --recreate
```
The old five hard-coded documents in the script conflict with these (for example the return window and delivery times), so remove them (see the steps file).
