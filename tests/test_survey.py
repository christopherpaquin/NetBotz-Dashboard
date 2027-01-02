from conftest import NOW, document

from scripts.survey_appliance import markdown, survey


def test_survey_has_names_and_types_but_no_values_or_ids():
    body = (
        '<variable varid="nbUser_SECRETID" classpath="/nbUser"><struct-val>'
        '<struct-element fieldid="userid"><string-val>SECRETNAME</string-val></struct-element>'
        '<struct-element fieldid="parm_0"><password-val>SECRET0</password-val></struct-element>'
        '<struct-element fieldid="parm_1"><u32-val>1</u32-val></struct-element></struct-val>'
        '<metadata slotid="nbLabel"><nls-string-val raw="SECRETRAW">SECRETLABEL</nls-string-val>'
        "</metadata></variable>"
    )
    text = markdown(survey(document(NOW, body)), "Test")
    assert "SECRET" not in text and str(NOW) not in text
    assert "- Fields: `parm_N` password/u32, `userid` string" in text
    assert "- Details: `nbLabel`" in text and "1 classes, 1 variables" in text
