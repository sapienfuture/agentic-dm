"""Reading a book whose every heading is an entry (13th Age), from synthetic lines.

`read_lines` takes lines rather than a file, so each rule is checked on a few
invented lines; no book text is in the repository.
"""

from backend.canon.outline import ChapterSpan, Line, OutlineSpec, read_lines
from backend.canon.srd import Span

SPEC = OutlineSpec(
    chapters=(
        ChapterSpan("Intro", 1),
        ChapterSpan("Combat Rules", 10, kind="RULE"),
        ChapterSpan("Monsters", 20, kind="MONSTER"),
    ),
    end_page=30,
    headings=(("Big-Bold", 22.0), ("Sub-Bold", 14.0), ("Spell-BoldIt", 12.0)),
    header_y=60.0,
    drop_fonts=("Sofia",),
)


def line(text, font="Body", size=9.0, page=10, y=200.0):
    return Line(page=page, y=y, spans=(Span(text, font, size, page),))


def big(text, **kw):
    return line(text, "Big-Bold", 22.0, **kw)


def sub(text, **kw):
    return line(text, "Sub-Bold", 14.0, **kw)


def names(report):
    return [(e.chapter, e.name) for e in report.entries]


def test_a_heading_starts_an_entry_and_its_prose_follows():
    report = read_lines([big("Rally"), line("You rally."), line("Once a battle.")], SPEC)
    assert names(report) == [("Combat Rules", "Rally")]
    assert report.entries[0].text == "You rally. Once a battle."


def test_a_smaller_heading_is_its_own_entry():
    lines = [big("Conditions"), line("Intro."), sub("Dazed"), line("Dazed text.")]
    report = read_lines(lines, SPEC)
    assert names(report) == [("Combat Rules", "Conditions"), ("Combat Rules", "Dazed")]
    assert report.entries[0].text == "Intro."


def test_a_heading_wrapped_over_two_lines_is_one():
    report = read_lines([big("Rolling for Icon"), big("Connections"), line("Text.")], SPEC)
    assert [e.name for e in report.entries] == ["Rolling for Icon Connections"]


def test_the_same_heading_on_another_page_is_not_a_wrap():
    report = read_lines([big("Fear", page=10), big("Fear", page=11), line("x", page=11)], SPEC)
    assert [e.name for e in report.entries] == ["Fear", "Fear"]


def test_drop_cap_duplicates_do_not_enter_a_heading():
    lines = [big("Character"), big("haracter"), big("Creation"), big("reation"), line("t")]
    assert [e.name for e in read_lines(lines, SPEC).entries] == ["Character Creation"]


def test_spans_of_one_heading_join_without_a_space():
    broken = Line(10, 200.0, (Span("Gather Pow", "Sub-Bold", 14.0, 10),
                              Span("er", "Sub-Bold", 14.0, 10)))
    assert [e.name for e in read_lines([broken, line("t")], SPEC).entries] == ["Gather Power"]


def test_the_same_size_in_another_face_is_prose():
    report = read_lines([big("Rally"), line("Bold sidebar", "Other-Bold", 14.0)], SPEC)
    assert report.entries[0].text == "Bold sidebar"


def test_running_headers_and_footer_fonts_are_dropped_and_counted():
    lines = [line("Special Actions 299", y=48.0), big("Rally"),
             line("folio", "Sofia-Light", 6.0, y=770.0), line("Body.")]
    report = read_lines(lines, SPEC)
    assert report.entries[0].text == "Body."
    assert report.dropped_footers == 2


def test_pages_outside_the_chapters_are_ignored():
    report = read_lines([big("Index", page=35), big("Cover", page=0)], SPEC)
    assert report.entries == []


def test_chapter_by_page_and_the_chapter_list_is_in_order():
    report = read_lines([big("A", page=10), big("B", page=20), line("t", page=20)], SPEC)
    assert names(report) == [("Combat Rules", "A"), ("Monsters", "B")]
    assert report.chapters == ["Intro", "Combat Rules", "Monsters"]
    assert report.entries[1].kind == "MONSTER"


def test_a_heading_that_repeats_the_chapter_title_on_its_first_page_is_skipped():
    report = read_lines([big("Combat Rules", page=10), line("Opening."), big("Rally")], SPEC)
    assert [e.name for e in report.entries] == ["Rally"]


def test_curly_quotes_are_straightened_so_the_slug_is_stable():
    report = read_lines([sub("Don’t Sweat Modifiers"), line("t")], SPEC)
    assert report.entries[0].name == "Don't Sweat Modifiers"


def test_prose_before_any_heading_belongs_to_no_entry():
    report = read_lines([line("Loose."), big("Rally")], SPEC)
    assert [e.name for e in report.entries] == ["Rally"]


def test_a_line_of_only_blank_spans_is_ignored():
    assert read_lines([line("  "), big("Rally"), line("t")], SPEC).entries[0].text == "t"


def _pdf(path):
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 100), "Rally", fontname="hebo", fontsize=22)
    page.insert_text((72, 130), "You rally once.", fontname="helv", fontsize=9)
    page.insert_text((72, 20), "Running header", fontname="helv", fontsize=9)
    doc.save(path)
    doc.close()


PDF_SPEC = OutlineSpec(
    chapters=(ChapterSpan("Combat Rules", 1),),
    end_page=2,
    headings=(("Helvetica-Bold", 22.0),),
)


def test_reading_a_pdf_gives_the_same_entries(tmp_path):
    from backend.canon.outline import read

    _pdf(tmp_path / "book.pdf")
    report = read(tmp_path / "book.pdf", PDF_SPEC)
    assert [(e.name, e.text) for e in report.entries] == [("Rally", "You rally once.")]
    assert report.dropped_footers == 1


def test_the_loader_reads_an_outline_book_without_writing(tmp_path):
    from backend.scripts.load_srd import load
    from backend.system import RuleDocument

    _pdf(tmp_path / "book.pdf")
    doc = RuleDocument(key="k", title="t", prefix="pytest-outline", edition="e", licence="l",
                       attribution="a", spec=PDF_SPEC, filename="book.pdf", public=False)
    totals = load(tmp_path / "book.pdf", doc, apply=False)
    assert totals["entries"] == 1 and totals["RULE"] == 1
