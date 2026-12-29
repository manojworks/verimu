"""The web pages (music player plan §7.1 to §7.3; slice P3), in Chromium at desktop and phone
sizes, against the real API and PostgreSQL. Each test names the part of the plan it covers."""

import re

from playwright.sync_api import Page, expect

LAG = "Lag Ja Gale"


def open_(page: Page, base: str, path: str = "/") -> Page:
    page.goto(base + path)
    expect(page.locator("main")).not_to_be_empty()
    return page


def internal_switch(page: Page):
    return page.get_by_role("switch", name="Internal view")


# Screens (§7.1) ----------------------------------------------------------------------

def test_home_shows_popular_moods_decades_and_artists(page, public_url):
    open_(page, public_url)
    expect(page.get_by_role("heading", name="What would you like to hear?")).to_be_visible()
    popular = page.get_by_role("region", name="Popular now")
    expect(popular.get_by_role("link", name=re.compile(LAG)).first).to_be_visible()
    expect(page.get_by_role("link", name="Love Songs")).to_be_visible()
    expect(page.get_by_role("link", name="1960s")).to_be_visible()
    expect(page.get_by_role("region", name="Artists")
           .get_by_role("link", name=re.compile("Lata Mangeshkar"))).to_be_visible()


def test_results_appear_as_you_type_in_either_script_and_with_misspellings(page, public_url):
    """§6.1, §7.1: one box, results as you type; script and spelling do not matter."""
    open_(page, public_url)
    page.get_by_role("searchbox").first.fill("lag jaa gale")
    expect(page).to_have_url(re.compile(r"/search\?q=lag(\+|%20)jaa(\+|%20)gale"))
    songs = page.get_by_role("region", name="Songs")
    expect(songs.get_by_role("link", name=re.compile(LAG))).to_be_visible()

    page.goto(public_url + "/search?q=" + "लग जा गले")
    expect(page.get_by_role("region", name="Songs")
           .get_by_role("link", name=re.compile(LAG))).to_be_visible()


def test_an_artist_is_the_top_result_and_tabs_filter(page, public_url):
    open_(page, public_url, "/search?q=lata")
    top = page.get_by_role("region", name="Top result")
    expect(top.get_by_role("link", name=re.compile("Lata Mangeshkar"))).to_be_visible()
    expect(top).to_contain_text("Artist")
    page.get_by_role("tab", name="Films").click()
    expect(page).to_have_url(re.compile(r"type=films"))
    expect(page.get_by_role("region", name="Top result")).to_have_count(0)


def test_lyrics_tab_shows_the_matching_line(page, public_url):
    open_(page, public_url, "/search?q=haseen+raat&type=lyrics")
    expect(page.get_by_role("link", name=re.compile(LAG))).to_contain_text("haseen raat")


def test_song_page_links_to_its_people_film_and_moods(page, public_url, ids):
    open_(page, public_url, f"/songs/{ids['lag']}")
    expect(page.get_by_role("heading", level=1)).to_have_text(LAG)
    expect(page.get_by_text("लग जा गले").first).to_be_visible()
    credits = page.get_by_role("region", name="Credits")
    for role, name in (("Singer", "Lata Mangeshkar"), ("Music director", "Madan Mohan"),
                       ("Lyricist", "Raja Mehdi Ali Khan"), ("Film", "Woh Kaun Thi"),
                       ("Released", "1964")):
        expect(credits).to_contain_text(role)
        expect(credits).to_contain_text(name)
    expect(page).to_have_title(f"{LAG} · Verimu")
    more = page.get_by_role("region", name=re.compile("More from"))
    expect(more.get_by_role("link", name=re.compile("Naina Barse"))).to_be_visible()

    credits.get_by_role("link", name="Madan Mohan").click()
    expect(page.get_by_role("heading", level=1)).to_have_text("Madan Mohan")
    page.go_back()
    page.get_by_role("link", name="Love Songs").click()
    expect(page.get_by_role("heading", level=1)).to_have_text("Love Songs")
    expect(page.get_by_role("link", name=re.compile(LAG))).to_be_visible()


def test_artist_and_film_pages(page, public_url, ids):
    open_(page, public_url, f"/people/{ids['lata']}")
    expect(page.get_by_role("heading", level=1)).to_have_text("Lata Mangeshkar")
    expect(page.get_by_text("3 songs · 2 films · 1962 to 1964")).to_be_visible()
    expect(page.get_by_role("button", name="Follow")).to_be_visible()
    page.get_by_role("region", name="Films").get_by_role("link", name=re.compile("Anpadh")).click()
    expect(page.get_by_role("heading", level=1)).to_have_text("Anpadh")
    expect(page.get_by_role("link", name=re.compile("Aap Ki Nazron Ne Samjha"))).to_be_visible()


def test_decade_page(page, public_url):
    open_(page, public_url, "/decades/1960")
    expect(page.get_by_role("heading", level=1)).to_have_text("1960s")
    expect(page.get_by_text("3 songs")).to_be_visible()
    expect(page.get_by_role("link", name=re.compile("Yeh Duniya"))).to_have_count(0)


def test_song_not_found_offers_suggestions(page, public_url, ids):
    """§7.1: Song not found says the song is not there yet."""
    open_(page, public_url, "/search?q=qqqq+xxxx")
    expect(page.get_by_role("heading", level=1)).to_contain_text("We don’t have “qqqq xxxx” yet.")
    expect(page.get_by_role("region", name="Popular now")).to_be_visible()
    open_(page, public_url, "/songs/999999")
    expect(page.get_by_role("heading", level=1)).to_have_text("We don't have that song yet.")
    open_(page, public_url, "/no/such/page")
    expect(page.get_by_role("heading", level=1)).to_have_text("We can't find that page.")


def test_placeholders_and_the_player_bar(page, public_url, ids):
    """§7.1: Profile, Library, Save, Follow and Play do nothing yet; the player bar says
    Playback coming soon on every width (product owner, 2026-12-29)."""
    open_(page, public_url, f"/songs/{ids['lag']}")
    expect(page.get_by_role("button", name="Play · coming soon")).to_be_disabled()
    expect(page.get_by_role("button", name=re.compile("Save to library"))).to_have_attribute(
        "aria-disabled", "true")
    expect(page.get_by_role("button", name="Profile").first).to_have_attribute(
        "aria-disabled", "true")
    player = page.get_by_role("region", name="Player")
    expect(player).to_be_visible()
    expect(player).to_contain_text("Playback coming soon")
    expect(player).to_contain_text(LAG)
    expect(player.get_by_role("button", name=re.compile("Play"))).to_be_disabled()


# Script (§7.2) ----------------------------------------------------------------------

def test_lyrics_switch_and_one_script_notes(page, public_url, ids):
    open_(page, public_url, f"/songs/{ids['lag']}")
    lyrics = page.get_by_role("region", name="Lyrics")
    expect(lyrics).to_contain_text("lag ja gale ke phir ye haseen raat")
    lyrics.get_by_role("button", name="देवनागरी").click()
    expect(lyrics).to_contain_text("लग जा गले कि फिर ये हसीं रात")
    expect(lyrics).not_to_contain_text("only")

    open_(page, public_url, f"/songs/{ids['aap']}")
    lyrics = page.get_by_role("region", name="Lyrics")
    expect(lyrics).to_contain_text("Lyrics available in English letters only")
    expect(lyrics.get_by_role("button", name="देवनागरी")).to_be_disabled()

    for song in ("naina", "yeh"):  # lyrics found wrong are hidden; none at all
        open_(page, public_url, f"/songs/{ids[song]}")
        expect(page.get_by_role("region", name="Lyrics")).to_contain_text(
            "Lyrics not available yet")


def test_end_users_see_english_letters_only(page, public_url, ids):
    """Product owner, 2026-12-29: the Devanagari choice waits for M2."""
    open_(page, public_url)
    expect(page.get_by_role("group", name="Names in")).to_have_count(0)


# The two modes (§7.1) ---------------------------------------------------------------

def test_production_has_no_internal_view_at_all(page, public_url, ids):
    """With the setting off there is no switch, `?view=internal` does nothing, and no
    internal field reaches the browser."""
    responses = []
    page.on("response", lambda r: responses.append(r) if "/api/" in r.url else None)
    open_(page, public_url, f"/songs/{ids['lag']}?view=internal")
    expect(page.get_by_role("heading", level=1)).to_have_text(LAG)
    expect(internal_switch(page)).to_have_count(0)
    expect(page.get_by_role("note")).to_have_count(0)
    expect(page.get_by_text("What the curator changed")).to_have_count(0)
    expect(page.locator(".internal-text, .internal-panel")).to_have_count(0)
    page.wait_for_load_state("networkidle")
    bodies = [r.text() for r in responses]
    assert bodies and not any('"internal"' in b for b in bodies)


def test_testers_switch_with_one_tap_and_it_is_remembered(page, tester_url, ids):
    open_(page, tester_url, f"/songs/{ids['lag']}")
    switch = internal_switch(page)
    expect(switch).to_have_attribute("aria-checked", "false")
    expect(page.get_by_text("What the curator changed")).to_have_count(0)

    switch.click()
    expect(switch).to_have_attribute("aria-checked", "true")
    expect(page.get_by_role("note")).to_contain_text("Internal view")
    changes = page.get_by_role("region", name="What the curator changed")
    expect(changes).to_contain_text("Release year")
    expect(changes).to_contain_text("1963")
    expect(changes).to_contain_text("1964")
    expect(page.get_by_role("region", name="Credits")).to_contain_text("Corrected by the curator")
    expect(page.get_by_role("region", name="Lyrics")).to_contain_text(
        "Checked: right song, complete")
    page.get_by_role("button", name="How we know").click()
    expect(page.get_by_role("region", name="Credits")).to_contain_text("on a citation")

    page.reload()
    expect(internal_switch(page)).to_have_attribute("aria-checked", "true")
    open_(page, tester_url, "/")
    expect(page.get_by_role("region", name="Progress")).to_contain_text("69,940")
    expect(page.get_by_role("region", name="Progress")).to_contain_text("popular · long-tail")

    open_(page, tester_url, "/?view=user")
    expect(internal_switch(page)).to_have_attribute("aria-checked", "false")
    expect(page.get_by_role("region", name="Progress")).to_have_count(0)


def test_a_link_can_open_the_internal_view(page, tester_url, ids):
    open_(page, tester_url, f"/people/{ids['lata']}?view=internal")
    expect(internal_switch(page)).to_have_attribute("aria-checked", "true")
    expect(page.get_by_text("Linked to catalog person")).to_be_visible()


def test_internal_devanagari_choice_marks_fallbacks(page, tester_url, ids):
    """§7.2: the preferred script when it exists, otherwise the other, marked in the internal
    view; never blank."""
    open_(page, tester_url, f"/songs/{ids['lag']}?view=internal")
    page.get_by_role("group", name="Names in").get_by_role("button", name="देवनागरी").click()
    expect(page.get_by_role("heading", level=1)).to_have_text("लग जा गले")
    credits = page.get_by_role("region", name="Credits")
    expect(credits).to_contain_text("Lata Mangeshkar")
    expect(credits).to_contain_text("no Devanagari yet")
    expect(page.get_by_role("region", name="Lyrics")).to_contain_text("लग जा गले कि")


# Phones (§7.1) ----------------------------------------------------------------------

def test_phone_layout_has_tabs_and_touch_sized_targets(page, tester_url, size):
    open_(page, tester_url)
    tabs = page.get_by_role("navigation", name="Tabs")
    if size == "desktop":
        expect(tabs).to_be_hidden()
        expect(page.get_by_role("navigation", name="Main")).to_be_visible()
        return
    expect(tabs).to_be_visible()
    expect(page.get_by_role("navigation", name="Main")).to_be_hidden()
    width = page.evaluate("document.documentElement.scrollWidth")
    assert width <= 390, f"page is {width}px wide on a 390px phone"
    targets = [tabs.get_by_role("link", name="Home"), tabs.get_by_role("link", name="Search"),
               internal_switch(page), page.get_by_role("button", name="Profile").first]
    for t in targets:
        box = t.bounding_box()
        assert box and box["height"] >= 44 and box["width"] >= 44, box
    tabs.get_by_role("link", name="Search").click()
    expect(page.get_by_role("searchbox")).to_be_focused()
