from storage.sqlite.files import FilesDatabase
from storage.sqlite.topics import TopicsDatabase


def test_a_post_counts_as_having_a_document_only_for_a_pdf_or_word_file(tmp_path):
    files = FilesDatabase(str(tmp_path / "files.db"))
    listed = ((1, 11, "研报.pdf"), (2, 12, "纪要.PDF"), (3, 13, "笔记.docx"), (4, 14, "说明.doc"),
              (5, 15, "录音.mp3"), (6, 16, "截图.png"), (7, None, "没有帖子.pdf"))
    for file_id, topic_id, name in listed:
        files.add_file(file_id=file_id, topic_id=topic_id, name=name, size=1)

    assert files.topics_with_documents() == {11, 12, 13, 14}
    files.close()


def test_the_post_store_names_the_posts_with_their_own_documents(tmp_path):
    topics = TopicsDatabase(str(tmp_path / "topics.db"))
    topics.import_topic_files(21, [{"file_id": 1, "name": "附件.pdf"}, {"file_id": 2, "name": "音频.mp3"}])
    topics.import_topic_files(22, [{"id": 3, "name": "附件.doc"}])
    topics.import_topic_files(23, [{"file_id": 4, "name": "图片.jpg"}])

    assert topics.topics_with_documents() == {21, 22}
    topics.close()


def test_text_lengths_come_oldest_first_without_reading_the_text(tmp_path):
    topics = TopicsDatabase(str(tmp_path / "topics.db"))
    for topic_id, create_time, text in ((9, "2026-12-02T09:00:00+0800", "晚"),
                                        (5, "2026-12-01T09:00:00+0800", "早" * 40),
                                        (7, "2026-12-01T15:00:00+0800", None)):
        topics.cursor.execute(
            "INSERT INTO topics (topic_id, group_id, type, create_time, text) VALUES (?, 0, 'talk', ?, ?)",
            (topic_id, create_time, text))
    topics.commit()

    # (topic_id, create_time, text length) in posting order, whatever the ids say
    assert [row[0] for row in topics.fetch_topic_text_lengths()] == [5, 7, 9]
    assert [row[2] for row in topics.fetch_topic_text_lengths()] == [40, 0, 1]
    topics.close()
