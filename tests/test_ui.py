from mindnotes.ui.app import serve_index, get_history


def test_ui_index():
    response = serve_index()
    assert response.status_code == 200
    html = response.body.decode("utf-8")
    assert "MINDNOTES BY OSE STUDIOS" in html
    assert "STORIES THAT MOVE" in html
    assert "#080D54" in html


def test_ui_history():
    result = get_history()
    assert "runs" in result
    assert isinstance(result["runs"], list)
