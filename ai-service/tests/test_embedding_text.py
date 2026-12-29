from app.embedding_text import build, language


def test_adds_file_path_language_and_java_declarations():
    text = build("src/Auth.java", "class Auth {}\npublic void authenticate() {}")

    assert "Repository source file: Auth.java" in text
    assert "Path: src/Auth.java" in text
    assert "Language: Java" in text
    assert "Declarations: class Auth, method authenticate" in text
    assert "Source code:\nclass Auth {}\npublic void authenticate() {}" in text


def test_detects_language_from_extension():
    assert language("app.py") == "Python"
    assert language("README") == "text"


def test_java_declarations_skip_control_flow_keywords():
    source = """
class FlowExample {
    void inspect() {
        if (ready) {}
        for (;;) {}
        while (ready) {}
        switch (state) {}
        try {} catch (RuntimeException error) {}
        synchronized (lock) {}
    }
}
"""

    text = build("FlowExample.java", source)

    assert "class FlowExample" in text
    assert "method inspect" in text
    for keyword in ("if", "for", "while", "switch", "catch", "synchronized"):
        assert f"method {keyword}" not in text
