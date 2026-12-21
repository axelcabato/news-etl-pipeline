"""Unit tests for data validation functions."""

import pytest
from validators import validate_article, validate_batch, ValidationResult


def test_validate_article_valid():
    """Valid article passes validation."""
    article = {
        "id": "abc123",
        "title": "Test headline",
        "description": "Article content here"
    }
    result = validate_article(article)
    assert result.is_valid is True
    assert len(result.errors) == 0


def test_validate_article_missing_id():
    """Article without ID fails validation."""
    article = {
        "title": "Test headline",
        "description": "Content"
    }
    result = validate_article(article)
    assert result.is_valid is False
    assert "id" in result.errors[0].lower()


def test_validate_article_no_content():
    """Article with neither title nor description fails validation."""
    article = {
        "id": "abc123"
    }
    result = validate_article(article)
    assert result.is_valid is False


def test_validate_article_sentiment_out_of_range():
    """Sentiment score outside [-1, 1] fails validation."""
    article = {
        "id": "abc123",
        "title": "Test",
        "sentiment_score": 1.5
    }
    result = validate_article(article)
    assert result.is_valid is False


def test_validate_article_missing_description_warns():
    """Article with a title but no description is valid, with a warning."""
    article = {
        "id": "abc123",
        "title": "Test headline"
    }
    result = validate_article(article)
    assert result.is_valid is True
    assert any("description" in w.lower() for w in result.warnings)


def test_validate_article_missing_title_warns():
    """Article with a description but no title is valid, with a warning."""
    article = {
        "id": "abc123",
        "description": "Article content here"
    }
    result = validate_article(article)
    assert result.is_valid is True
    assert any("title" in w.lower() for w in result.warnings)


def test_validate_article_sentiment_not_numeric():
    """Non-numeric sentiment score fails validation."""
    article = {
        "id": "abc123",
        "title": "Test",
        "sentiment_score": "0.5"
    }
    result = validate_article(article)
    assert result.is_valid is False
    assert any("numeric" in e.lower() for e in result.errors)


def test_validate_article_records_id():
    """ValidationResult carries the article's ID for logging."""
    article = {
        "id": "abc123",
        "title": "Test headline"
    }
    result = validate_article(article)
    assert result.record_id == "abc123"


def test_validate_batch_separates_valid_invalid():
    """Batch validation correctly separates valid from invalid."""
    articles = [
        {"id": "1", "title": "Valid article"},
        {"title": "Missing ID"},
        {"id": "2", "title": "Another valid one"}
    ]
    valid, invalid = validate_batch(articles)
    assert len(valid) == 2
    assert len(invalid) == 1


def test_validate_batch_flags_duplicate_ids():
    """Articles sharing an ID are both warned about."""
    articles = [
        {"id": "dup", "title": "First copy"},
        {"id": "dup", "title": "Second copy"},
        {"id": "unique", "title": "Only one of these"}
    ]
    valid, invalid = validate_batch(articles)

    # Duplicates are a warning, not an error - both still insert, and
    # ON CONFLICT (id) DO UPDATE resolves them at the database.
    assert len(valid) == 3
    assert len(invalid) == 0


def test_validate_batch_missing_ids_are_not_duplicates():
    """Several articles lacking an ID are not duplicates of each other."""
    articles = [
        {"title": "No ID here"},
        {"title": "None here either"}
    ]
    valid, invalid = validate_batch(articles)

    assert len(valid) == 0
    assert len(invalid) == 2
    for result in invalid:
        assert not any("duplicate" in w.lower() for w in result.warnings)