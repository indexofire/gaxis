#!/usr/bin/env python3
"""Regenerate docs/recipes.md and docs/recipes.zh.md from the recipe registries."""

from __future__ import annotations

from pathlib import Path

from gaxis.service import recipe_catalog

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"

(DOCS / "recipes.md").write_text(recipe_catalog(lang="en"), encoding="utf-8")
(DOCS / "recipes.zh.md").write_text(recipe_catalog(lang="zh"), encoding="utf-8")
print(f"wrote {DOCS / 'recipes.md'} and {DOCS / 'recipes.zh.md'}")
