from credit_risk.storage import compute_hash, save_file, stored_path


def test_same_content_gives_same_hash():
    assert compute_hash(b"report") == compute_hash(b"report")


def test_different_content_gives_different_hash():
    assert compute_hash(b"report") != compute_hash(b"Report")


def test_save_file_uses_the_hash_as_name(tmp_path):
    path = save_file(b"%PDF-1.7 test", "abc123", tmp_path)
    assert path.name == "abc123.pdf"
    assert path.read_bytes() == b"%PDF-1.7 test"


def test_a_path_saved_on_windows_is_found_in_a_container():
    path = stored_path(r"storage\reports\document_1_report_2.pdf")
    assert path.as_posix() == "storage/reports/document_1_report_2.pdf"
