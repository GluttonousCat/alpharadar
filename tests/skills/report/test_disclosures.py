import json

from skills.report.document import Document, Segment, cut_disclosures
from skills.report.extraction import analyze_document


def pages(*texts):
    return Document([Segment(number, number, text) for number, text in enumerate(texts, 1)], "pdf_ocr", len(texts))


def test_a_disclosure_heading_in_the_back_of_the_report_ends_the_text_and_keeps_what_precedes_it():
    document = pages("thesis", "valuation\n## Important Disclosures\nBarclays Research is produced by the Investment Bank.",
                     "Regulatory disclosures\nDisclosures required by United States laws and regulations.")
    trimmed, page = cut_disclosures(document)
    assert page == 2
    assert [segment.text for segment in trimmed.segments] == ["thesis", "valuation"]
    assert [segment.number for segment in trimmed.segments] == [1, 2]       # citations keep their segment numbers
    assert len(document.segments) == 3                                     # the document itself is not changed


def test_a_heading_in_the_front_of_the_report_is_a_table_of_contents_and_is_ignored():
    document = pages("cover", "Important Disclosures", "body", "body", "body", "body")
    trimmed, page = cut_disclosures(document)
    assert trimmed is document and page is None


def test_a_table_of_contents_row_naming_the_appendix_is_not_the_appendix():
    document = pages("cover", "body", "body", "body", "Disclosure Appendix | 69\nCompany | 3", "body")
    trimmed, page = cut_disclosures(document)
    assert trimmed is document and page is None


def test_valuation_and_risks_inside_the_appendix_are_kept_and_the_cut_falls_on_the_regulatory_text():
    appendix = ("DISCLOSURE APPENDIX\nI. REQUIRED DISCLOSURES\nReferences to the Firm in these disclosures relate to the entities below.\n"
                "## VALUATION METHODOLOGY\nExample Co\nWe value Example at USD 10 a share, on 10x next year's earnings.\n"
                "## RISKS\nExample Co\nDownside risks:\n- Slower growth.\n"
                "## RATINGS DEFINITIONS, BENCHMARKS AND DISTRIBUTION\nThe brand rates stocks on forecasts of relative performance.")
    document = pages("thesis", "estimates", appendix, "Autonomous brand rates common stocks as indicated below.")
    trimmed, page = cut_disclosures(document)
    assert page == 3
    assert trimmed.segments[-1].text.endswith("- Slower growth.")
    assert "RATINGS DEFINITIONS" not in trimmed.segments[-1].text


def test_a_chinese_broker_has_the_same_kind_of_tail():
    document = pages("正文", "正文", "风险提示\n需求下滑。\n分析师声明\n本报告作者在此声明。", "免责声明\n本报告仅供客户使用。")
    trimmed, page = cut_disclosures(document)
    assert page == 3
    assert trimmed.segments[-1].text == "风险提示\n需求下滑。"


def test_a_report_without_such_a_heading_is_left_whole():
    document = pages("thesis", "valuation", "risks")
    trimmed, page = cut_disclosures(document)
    assert trimmed is document and page is None


def test_the_analysis_reads_up_to_the_heading_and_says_where_the_disclosures_begin():
    document = pages("Example Securities Research\nWe expect sales to grow 5%.", "Analyst Certification\nWe hereby certify that the views expressed are our own.")
    asked = []

    class LLM:
        def stream(self, prompt):
            asked.append(prompt)
            yield json.dumps({"evidence": [], "core_view": "无", "key_points": [], "risks": []})

    result = list(analyze_document(document, "样本", LLM(), streaming=True))[-1]["data"]
    assert len(asked) == 1 and "We expect sales to grow 5%." in asked[0] and "hereby certify" not in asked[0]
    assert result["coverage"]["disclosures_from_page"] == 2
    assert result["coverage"]["segment_count"] == 1 and result["coverage"]["page_count"] == 2
