from ukunits.documents.ixbrl import read_ixbrl

DOC = b"""<?xml version="1.0" encoding="utf-8"?>
<html xmlns:ix="http://www.xbrl.org/2013/inlineXBRL">
<head><title>t</title><style>.x{}</style><script>alert(1)</script></head>
<body>
<div style="display:none"><ix:header><ix:resources>
  <xbrli:context id="c-civil"><xbrli:entity><xbrli:segment>
    <xbrldi:explicitMember dimension="ifrs-full:SegmentsAxis">rr:CivilAerospaceMember</xbrldi:explicitMember>
  </xbrli:segment></xbrli:entity></xbrli:context>
  <xbrli:context id="c-def"><xbrli:entity><xbrli:segment>
    <xbrldi:explicitMember dimension="ifrs-full:SegmentsAxis">rr:DefenceMember</xbrldi:explicitMember>
  </xbrli:segment></xbrli:entity></xbrli:context>
</ix:resources></ix:header></div>
<div class="portraitpage"><p>Strategic report</p><p>The Group has three divisions.</p></div>
<div class="portraitpage"><table><tr><td>Civil Aerospace</td>
  <td><ix:nonFraction name="ifrs-full:Revenue" contextRef="c-civil">9,000</ix:nonFraction></td></tr></table></div>
</body></html>"""


def test_pages_split_on_page_containers_and_hidden_parts_dropped():
    doc = read_ixbrl(DOC)
    assert doc.page_marks_found
    assert doc.pages[0] == "Strategic report\n\nThe Group has three divisions."
    assert doc.pages[1] == "Civil Aerospace 9,000"
    assert all("alert" not in p and "SegmentsAxis" not in p for p in doc.pages)


def test_facts_and_segment_members():
    doc = read_ixbrl(DOC)
    fact = doc.facts[0]
    assert (fact.name, fact.context, fact.value, fact.page) == ("ifrs-full:Revenue", "c-civil", "9,000", 2)
    assert doc.segment_members() == {"ifrs-full:SegmentsAxis": {"rr:CivilAerospaceMember", "rr:DefenceMember"}}
