# -*- encoding: utf-8 -*-
"""
content/ — content asset pipeline: data/reports -> profile -> WeChat article

- profile.py   listed-company profile (eight sections, pure data, reuses the MCP tool layer)
- article.py   WeChat official-account article (stock-profile mode / report-topic
               summary mode, built-in compliance disclaimer)
- prompts.py   prompts (data discipline: no fabricated numbers; copyright
               discipline: views paraphrased with the institution credited)
- cli.py       python -m skills.content profile|article|interpret

Output directories: output/articles/ (WeChat markdown)
"""
