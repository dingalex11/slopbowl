"""One address per screen: the shell is navigated by URL, not by hidden classes.

The routing and the challenge screen live in the browser, so — like the other frontend
tests here — these assert on the source. What they protect:

* every screen is reachable at a hash URL, and the home page carries the links (the bottom
  dock that used to carry them is gone)
* the packet converter and the analytics are real screens now, while the login form stays
  an overlay that is itself addressed
* joining a challenge lands on the challenge screen and does NOT begin the packet: the read
  starts when Start is pressed, and then the play area is the only thing on screen
* a shared link (#/challenge/CODE) resumes a claimed attempt and asks for a name otherwise
"""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INDEX_SOURCE = (ROOT / "index.html").read_text(encoding="utf-8")
ROUTER_SOURCE = (ROOT / "static/js/router.js").read_text(encoding="utf-8")
SHELL_SOURCE = (ROOT / "static/js/slopbowl_ui.js").read_text(encoding="utf-8")
BUZZPOINT_SOURCE = (ROOT / "static/js/buzzpoint.js").read_text(encoding="utf-8")
UI_SOURCE = (ROOT / "static/js/ui.js").read_text(encoding="utf-8")
AUTH_SOURCE = (ROOT / "static/js/auth.js").read_text(encoding="utf-8")

# Every screen a visitor can open, and the address that opens it.
SCREEN_URLS = (
    "#/", "#/board", "#/analytics", "#/converter", "#/solo", "#/settings",
    "#/in-person", "#/hud", "#/bank",
)


def function_source(source, name):
    """The text of one top-level function, from its definition to its closing brace."""
    start = source.index(f"function {name}(")
    end = source.index("\n}\n", start) + 3
    return source[start:end]


class RouteTableTests(unittest.TestCase):
    def test_every_slide_screen_has_a_route(self):
        self.assertIn("const SLIDES = {", ROUTER_SOURCE)
        for name, number in (("home", 1), ("online", 3), ("'in-person'", 4), ("'in-person-ai'", 4), ("hud", 5),
                             ("bank", 6), ("prematch", 7), ("buzzer", 8), ("lobby", 9),
                             ("'mod-setup'", 10), ("solo", 11), ("board", 13)):
            self.assertIn(f"{name}: {number}", ROUTER_SOURCE,
                          f"slide screen {name} must keep its address")

    def test_the_stations_that_were_popups_have_their_own_screens(self):
        self.assertIn("const STATIONS = {", ROUTER_SOURCE)
        self.assertIn("converter: 'screen-converter'", ROUTER_SOURCE)
        self.assertIn("analytics: 'screen-analytics'", ROUTER_SOURCE)
        self.assertIn("challenge: 'screen-challenge'", ROUTER_SOURCE)
        self.assertIn("profile: 'screen-profile'", ROUTER_SOURCE)

    def test_the_router_listens_to_every_way_a_url_changes(self):
        self.assertIn("window.addEventListener('hashchange'", ROUTER_SOURCE)
        self.assertIn("window.addEventListener('popstate'", ROUTER_SOURCE)
        self.assertIn("window.history.pushState({ route: target }", ROUTER_SOURCE)
        self.assertIn("window.history.replaceState({ route: target }", ROUTER_SOURCE)

    def test_the_router_publishes_the_route_the_screen_will_need(self):
        self.assertIn("window.routerNavigate = navigate;", ROUTER_SOURCE)
        self.assertIn("window.routerHashForSlide = hashForSlide;", ROUTER_SOURCE)
        self.assertIn("window.routerCloseLogin = closeLogin;", ROUTER_SOURCE)
        self.assertIn("new CustomEvent('app:view'", ROUTER_SOURCE)

    def test_a_challenge_or_room_url_carries_its_code(self):
        self.assertIn("params.code = String(parts[1] || '').toLowerCase();", ROUTER_SOURCE)
        self.assertIn("if (name === 'challenge') return p.code ? `#/challenge/${encodeURIComponent(p.code)}`", ROUTER_SOURCE)
        self.assertIn("if (name === 'join')", ROUTER_SOURCE)
        self.assertIn("#/join/", ROUTER_SOURCE)

    def test_an_unknown_address_lands_home_instead_of_a_blank_page(self):
        self.assertIn("if (NAMES.indexOf(name) === -1)", ROUTER_SOURCE)
        self.assertIn("navigate('#/', { replace: true, force: true });", ROUTER_SOURCE)

    def test_the_router_loads_before_anything_that_navigates(self):
        self.assertLess(INDEX_SOURCE.index("static/js/router.js"),
                        INDEX_SOURCE.index("static/js/slopbowl_ui.js"))
        self.assertLess(INDEX_SOURCE.index("static/js/router.js"),
                        INDEX_SOURCE.index("static/js/ui.js"))


class ScreenLinkTests(unittest.TestCase):
    def test_the_bottom_dock_is_gone(self):
        self.assertNotIn("<!-- Bottom Nav Dock -->", INDEX_SOURCE)
        self.assertNotIn("nav-dock-btn", INDEX_SOURCE)
        self.assertNotIn("nav-btn-", INDEX_SOURCE)

    def test_the_home_page_carries_all_five_ways_in(self):
        """Online AI, in-person AI, manual read, solo and Buzzboard are the main doors."""
        for call in ("navigateTo(3)", "navigateTo(4)", "openSoloSetup()"):
            self.assertIn(call, INDEX_SOURCE, f"no door for {call}")
        self.assertIn("AI Read / Judge", INDEX_SOURCE)
        self.assertIn("In-Person AI Judge", INDEX_SOURCE)
        self.assertIn("#/in-person-ai", INDEX_SOURCE)
        self.assertIn("Manual Read", INDEX_SOURCE)
        self.assertIn('href="#/board"', INDEX_SOURCE)
        # The header carries the packet upload and the stats station.
        self.assertIn('href="#/bank"', INDEX_SOURCE)
        self.assertIn('href="#/analytics"', INDEX_SOURCE)
        self.assertIn("data-route=", INDEX_SOURCE)

    def test_the_every_other_screen_row_is_gone(self):
        self.assertNotIn("Every other screen", INDEX_SOURCE)

    def test_the_buzzboard_challenge_is_a_main_card(self):
        """The contest is a top-level mode, not a small link at the bottom."""
        grid = INDEX_SOURCE[INDEX_SOURCE.index('id="home-main-cards"')
                            :INDEX_SOURCE.index("<!-- Slide 1 Footer Buttons -->")]
        self.assertIn('href="#/board"', grid)
        self.assertIn('data-route="board"', grid)
        self.assertIn("Buzzboard Challenge", grid)
        # A real link, so it is keyboard-reachable and marks the screen it opens.
        self.assertIn("app-nav-link", grid)

    def test_the_packet_converter_button_is_the_pdf_upload(self):
        """The PDF parser is the packet upload now: the button opens it instead of the
        raw-text converter, which stays reachable from the parser screen itself."""
        header = INDEX_SOURCE[INDEX_SOURCE.index('<header'):INDEX_SOURCE.index('</header>')]
        footer = INDEX_SOURCE[INDEX_SOURCE.index("<!-- Slide 1 Footer Buttons -->")
                              :INDEX_SOURCE.index('id="slide-2"')]
        self.assertIn('href="#/bank"', header)
        self.assertIn("PDF Upload", header)
        self.assertNotIn('href="#/converter"', header)
        self.assertIn('href="#/bank"', footer)
        self.assertIn("PDF upload", footer)
        self.assertNotIn('href="#/converter"', footer)
        # The raw-text converter is still reachable from the parser screen it now sits behind.
        self.assertIn('href="#/converter"', INDEX_SOURCE)

    def test_screen_links_keep_their_role_gating(self):
        self.assertIn("app-nav-link moderator-nav-control", INDEX_SOURCE)
        self.assertIn("querySelectorAll('.moderator-nav-control')", SHELL_SOURCE)
        self.assertIn("querySelectorAll('.player-nav-control')", SHELL_SOURCE)

    def test_the_current_screen_is_marked_from_the_route(self):
        self.assertIn("function setActiveNav(name)", ROUTER_SOURCE)
        self.assertIn("el.classList.toggle('is-active', active);", ROUTER_SOURCE)
        self.assertIn(".app-nav-link.is-active {", INDEX_SOURCE)

    def test_navigate_to_writes_a_url_instead_of_hiding_dom(self):
        body = function_source(SHELL_SOURCE, "navigateTo")
        self.assertIn("window.routerNavigate(window.routerHashForSlide(slideNum));", body)
        self.assertNotIn("classList.add('hidden')", body.split("// Fallback")[0])

    def test_a_popup_is_closed_by_its_url_and_not_only_by_a_hidden_class(self):
        self.assertIn("window.routerNavigate('#/login');", SHELL_SOURCE)
        self.assertIn("window.routerCloseLogin();", SHELL_SOURCE)
        self.assertIn("if (e.key === 'Escape') closeModal('auth-modal');", SHELL_SOURCE)
        self.assertNotIn("['auth-modal', 'converterModal', 'analyticsModal']", SHELL_SOURCE)


class PopupToScreenTests(unittest.TestCase):
    def test_the_converter_and_analytics_are_screens(self):
        self.assertIn('id="screen-converter" class="slide-view hidden', INDEX_SOURCE)
        self.assertIn('id="screen-analytics" class="slide-view hidden', INDEX_SOURCE)
        # The popup wrappers are gone, not merely renamed.
        self.assertNotIn('id="converterModal"', INDEX_SOURCE)
        self.assertNotIn('id="analyticsModal"', INDEX_SOURCE)
        self.assertNotIn('max-h-[90vh] overflow-y-auto custom-scrollbar', INDEX_SOURCE)
        self.assertNotIn("closeModal('converterModal')", INDEX_SOURCE)
        self.assertNotIn("closeModal('analyticsModal')", INDEX_SOURCE)

    def test_loading_a_converted_packet_leaves_the_converter_screen(self):
        self.assertIn("if (typeof window.routerNavigate === 'function') window.routerNavigate('#/');", SHELL_SOURCE)

    def test_login_is_still_an_overlay(self):
        self.assertIn('id="auth-modal" class="fixed inset-0 z-50', INDEX_SOURCE)


class ChallengeScreenTests(unittest.TestCase):
    def test_the_screen_has_four_stages(self):
        self.assertIn('id="screen-challenge" class="slide-view hidden', INDEX_SOURCE)
        for stage in ('id="challenge-stage-join"', 'id="challenge-stage-start"',
                      'id="buk-run"', 'id="challenge-stage-done"'):
            self.assertIn(stage, INDEX_SOURCE)
        self.assertIn("join: 'challenge-stage-join', start: 'challenge-stage-start',", BUZZPOINT_SOURCE)
        self.assertIn("run: 'buk-run', done: 'challenge-stage-done',", BUZZPOINT_SOURCE)

    def test_the_run_lives_in_the_challenge_screen_not_the_board(self):
        challenge_at = INDEX_SOURCE.index('id="screen-challenge"')
        run_at = INDEX_SOURCE.index('id="buk-run"')
        converter_at = INDEX_SOURCE.index('id="screen-converter"')
        self.assertLess(challenge_at, run_at)
        self.assertLess(run_at, converter_at)
        # The board slide keeps the captain tools and the join card, and nothing else.
        board_at = INDEX_SOURCE.index('id="slide-13"')
        self.assertLess(board_at, challenge_at)
        board_slice = INDEX_SOURCE[board_at:challenge_at]
        self.assertIn('id="buk-board"', board_slice)
        self.assertNotIn('id="buk-run"', board_slice)

    def test_joining_does_not_start_the_packet(self):
        body = function_source(BUZZPOINT_SOURCE, "bukJoinFromBoard")
        self.assertIn("await bukClaimAttempt(code, displayName);", body)
        self.assertIn("window.routerNavigate(`#/challenge/", body)
        self.assertNotIn("bukStartQuestion", body)

    def test_the_start_button_is_what_begins_the_read(self):
        body = function_source(BUZZPOINT_SOURCE, "bukStartChallenge")
        self.assertIn("await bukApi(`/api/challenges/${encodeURIComponent(bukRun.code)}/next`)", body)
        self.assertIn("bukShowStage('run');", body)
        self.assertIn("bukStartQuestion(next);", body)
        self.assertIn('id="buk-start-btn"', INDEX_SOURCE)
        self.assertIn("startBtn.addEventListener('click', bukStartChallenge);", BUZZPOINT_SOURCE)

    def test_the_start_screen_shows_the_settings_the_captain_chose(self):
        body = function_source(BUZZPOINT_SOURCE, "bukRenderChallengeStart")
        self.assertIn("set('buk-start-count'", body)
        self.assertIn("meta.readBonuses ? 'On (20s)' : 'Off'", body)
        self.assertIn("meta.displayMode === 'audio-only' ? 'Audio only' : 'Words + audio'", body)
        self.assertIn("(meta.packetSummary || {}).subjects", body)
        body_start = function_source(BUZZPOINT_SOURCE, "bukShowStartStage")
        self.assertIn("/api/challenges/${encodeURIComponent(bukRun.code)}", body_start)

    def test_a_rejoin_says_resume(self):
        self.assertIn("bukRun.joinStatus === 'resumed' ? 'Resume challenge' : 'Start challenge'",
                      BUZZPOINT_SOURCE)
        self.assertIn("bukRun.joinStatus = 'resumed';", BUZZPOINT_SOURCE)

    def test_a_challenge_query_redirects_like_a_room_query(self):
        # ?challenge=CODE is a pasted link the same way ?room=CODE is: it must land on the
        # challenge screen, not the home page and not a blank route.
        self.assertIn("const search = new URLSearchParams(window.location.search);", ROUTER_SOURCE)
        self.assertIn("const challenge = (search.get('challenge') || '').trim().toLowerCase();", ROUTER_SOURCE)
        self.assertIn("replace(`#/challenge/${encodeURIComponent(challenge)}`, { force: true, instant: true });",
                      ROUTER_SOURCE)
        self.assertIn("if (challenge && atHome)", ROUTER_SOURCE)

    def test_the_join_form_shows_the_code_from_the_link(self):
        self.assertIn('id="buk-join-code"', INDEX_SOURCE)
        self.assertIn("const joinCode = bukEl('buk-join-code');", BUZZPOINT_SOURCE)
        self.assertIn("joinCode.value = bukRun.code || '';", BUZZPOINT_SOURCE)
        body = function_source(BUZZPOINT_SOURCE, "bukJoinFromScreen")
        self.assertIn("const codeEl = bukEl('buk-join-code');", body)
        self.assertIn("Enter the challenge code from your link.", body)
        enter = function_source(BUZZPOINT_SOURCE, "bukEnterChallenge")
        self.assertIn("if (!clean) { bukRun.code = ''; bukShowStage('join'); return; }", enter)

    def test_a_shared_link_is_handled_on_the_first_load(self):
        # The router applies the address from its own DOMContentLoaded listener, which runs
        # before bukInit's. An app:view listener added inside bukInit therefore missed a
        # freshly opened link and left the challenge screen empty. It must be registered at
        # parse time instead.
        self.assertNotIn("document.addEventListener('app:view'", function_source(BUZZPOINT_SOURCE, "bukInit"))
        self.assertIn("document.addEventListener('app:view'", BUZZPOINT_SOURCE)
        self.assertLess(BUZZPOINT_SOURCE.index("document.addEventListener('app:view'"),
                        BUZZPOINT_SOURCE.index("if (document.readyState === 'loading') {"))

    def test_a_shared_link_asks_for_a_name_and_resumes_a_claimed_attempt(self):
        body = function_source(BUZZPOINT_SOURCE, "bukEnterChallenge")
        # 403 is "join this challenge before playing": the member has not claimed it yet.
        self.assertIn("if (err.status === 403)", body)
        self.assertIn("bukShowStage('join');", body)
        self.assertIn("if (bukRun.claimedCode === clean) { bukShowStartStage(); return; }", body)
        self.assertIn("const next = await bukApi(`/api/challenges/${encodeURIComponent(clean)}/next`)", body)
        self.assertIn("document.addEventListener('app:view'", BUZZPOINT_SOURCE)
        self.assertIn("bukEnterChallenge(detail.params ? detail.params.code : '');", BUZZPOINT_SOURCE)

    def test_a_claimed_attempt_is_never_entered_twice(self):
        self.assertIn("function bukIsEntered(code)", BUZZPOINT_SOURCE)
        self.assertIn("if (bukIsEntered(clean)) return;", BUZZPOINT_SOURCE)

    def test_the_captain_gets_a_link_to_the_challenge(self):
        self.assertIn("async function bukCopyChallengeLink(code)", BUZZPOINT_SOURCE)
        self.assertIn("`${window.location.origin}${window.location.pathname}#/challenge/${code}`",
                      BUZZPOINT_SOURCE)
        self.assertIn('id="buk-captain-link"', INDEX_SOURCE)

    def test_exiting_asks_and_returns_to_the_board(self):
        body = function_source(BUZZPOINT_SOURCE, "bukExitChallenge")
        self.assertIn("window.confirm(", body)
        self.assertIn("window.routerNavigate('#/board');", body)
        # Nothing stays armed behind the exit: re-entering the URL decides the stage again.
        self.assertIn("bukShowStage('none');", body)
        self.assertIn("bukRun.stage = stage === 'none' ? null : stage;", BUZZPOINT_SOURCE)

    def test_leaving_by_any_route_stops_the_read(self):
        """The back button is not an exit, but it must not leave a question being read."""
        body = function_source(BUZZPOINT_SOURCE, "bukLeaveChallengeScreen")
        self.assertIn("bukStopDelivery();", body)
        self.assertIn("bukRun.question = null;", body)
        self.assertIn("bukShowStage('none');", body)
        self.assertIn("if (detail.name !== 'challenge') {", BUZZPOINT_SOURCE)
        self.assertIn("bukLeaveChallengeScreen();", BUZZPOINT_SOURCE)

    def test_the_finished_run_gives_way_to_the_summary(self):
        body = function_source(BUZZPOINT_SOURCE, "bukFinishRun")
        self.assertIn("bukShowStage('done');", body)
        self.assertIn("bukRenderOwnSummary();", body)
        self.assertIn('id="buk-own-summary" class="mt-4"></div>', INDEX_SOURCE)
        self.assertIn('href="#/board"', INDEX_SOURCE)

    def test_a_run_owns_the_window(self):
        self.assertIn("document.body.classList.toggle('app-focus', route.name === 'challenge');",
                      ROUTER_SOURCE)
        self.assertIn("body.app-focus > header {", INDEX_SOURCE)
        self.assertIn('id="buk-exit"', INDEX_SOURCE)


class HeaderScoreTests(unittest.TestCase):
    """The team scores in the header belong to a match, not to the site chrome."""

    def test_the_scores_are_hidden_unless_a_match_screen_is_open(self):
        self.assertIn('id="header-match-score"', INDEX_SOURCE)
        # Hidden by default: navigating anywhere starts from "no scores on screen".
        self.assertIn("#header-match-score {\n      display: none;", INDEX_SOURCE)
        self.assertIn("#header-match-score.is-live {", INDEX_SOURCE)
        self.assertIn("const LIVE_SCORE_SCREENS = ['hud', 'buzzer'];\n", ROUTER_SOURCE)

    def test_the_hud_keeps_its_scores_hidden_until_the_match_begins(self):
        # router.js is written inside an IIFE, so its functions close on an indented brace.
        start = ROUTER_SOURCE.index("function updateHeaderScore()")
        body = ROUTER_SOURCE[start:ROUTER_SOURCE.index("\n  }\n", start)]
        self.assertIn("const overlay = document.getElementById('match-start-overlay');", body)
        self.assertIn("!overlay.classList.contains('hidden')", body)
        self.assertIn("pill.classList.toggle('is-live', live);", body)

    def test_every_screen_change_and_the_begin_button_re_ask(self):
        self.assertIn("document.body.setAttribute('data-view', route.name);\n    updateHeaderScore();",
                      ROUTER_SOURCE)
        self.assertIn("window.updateHeaderScore = updateHeaderScore;", ROUTER_SOURCE)
        body = function_source(UI_SOURCE, "beginMatch")
        self.assertIn("if (typeof window.updateHeaderScore === 'function') window.updateHeaderScore();", body)


class ManualEntryPointTests(unittest.TestCase):
    def test_a_manual_match_asks_the_server_to_make_its_room(self):
        # Creating the rooms document from the browser made Start Match depend on the
        # deployed Firestore rules; the authenticated backend now owns that write.
        body = function_source(UI_SOURCE, "startInPersonMatch")
        self.assertIn("const aiMode = window.inPersonSetupMode === 'ai';", body)
        self.assertIn("window.createInPersonAiRoomApi : window.createInPersonRoomApi", body)
        self.assertIn("const room = await createRoomApi();", body)
        self.assertNotIn("ensureRoomOwnership", body)
        self.assertNotIn("generateInPersonRoomCode", UI_SOURCE)

    def test_switching_from_ai_to_manual_closes_the_old_station(self):
        self.assertIn("function closePreviousSocketForSwitch()", UI_SOURCE)
        self.assertIn("closePreviousSocketForSwitch();", function_source(UI_SOURCE, "connectToRoom"))
        body = function_source(UI_SOURCE, "startInPersonMatch")
        self.assertIn("window.ManualReader?.isManual()", body)
        self.assertIn("closePreviousSocketForSwitch();", body)

    def test_ai_setup_never_reuses_a_live_manual_room(self):
        # An open manual station must only be reused by the manual setup. Otherwise
        # Start AI Match would send the packet into the manual room instead of
        # allocating an in_person_ai room.
        body = function_source(UI_SOURCE, "startInPersonMatch")
        self.assertIn("const reuseManualRoom = !aiMode", body)
        self.assertIn("&& window.ManualReader?.isManual()", body)
        self.assertIn("&& !(window.LocalMode && window.LocalMode.isLocalRoom(window.activeRoomId));", body)
        self.assertIn("if (reuseManualRoom) {", body)

    def test_setup_stages_the_packet_until_the_match_starts(self):
        body = function_source(UI_SOURCE, "startInPersonMatch")
        self.assertIn("window.pendingBank = bankJson;", UI_SOURCE)
        self.assertIn("window._manualSetupPending = true;", body)
        load = function_source(UI_SOURCE, "openManualHudAfterSetup")
        self.assertIn("sendEvent('LOAD_BANK', { bank: window.pendingBank });", load)
        self.assertIn("sendEvent('SAVE_ROSTER', rosterData);", load)

    def test_setup_has_an_optional_camera_and_no_room_code(self):
        setup = INDEX_SOURCE[INDEX_SOURCE.index('id="slide-4"')
                             :INDEX_SOURCE.index('id="slide-5"')]
        self.assertIn("camera-select", setup)
        self.assertIn("Enable camera buzz", setup)
        self.assertIn("Off by default", setup)
        self.assertNotIn("room-id-input", setup)
        self.assertNotIn("Create room", setup)
        self.assertIn("startInPersonMatch()", setup)

    def test_setup_can_start_either_in_person_mode(self):
        setup = INDEX_SOURCE[INDEX_SOURCE.index('id="slide-4"')
                             :INDEX_SOURCE.index('id="slide-5"')]
        self.assertIn('id="manual-reader-setup-card"', setup)
        self.assertIn('id="ai-judge-setup-card"', setup)
        self.assertIn("AI Read / Judge Station", setup)
        self.assertIn("window.createInPersonAiRoomApi", UI_SOURCE)
        self.assertIn("applyInPersonSetupMode", UI_SOURCE)
        self.assertIn("createInPersonAiRoomApi", AUTH_SOURCE)

    def test_the_manual_hud_has_its_reader_and_buzzpoint_controls(self):
        for element in ('id="manual-reader-panel"', 'id="reader-question-text"',
                        'id="reader-answer-key"', 'id="manual-team-a-buzzers"',
                        'id="manual-team-b-buzzers"', 'id="btn-override-last-question"',
                        'id="btn-manual-correct"', 'id="btn-manual-incorrect"',
                        'id="btn-dead-tossup"', 'id="btn-end-buzzpoint"',
                        'id="btn-manual-bonus-read"', 'id="manual-clock-wrap"',
                        'id="btn-hud-camera"'):
            self.assertIn(element, INDEX_SOURCE)
        self.assertNotIn('id="btn-manual-question-read"', INDEX_SOURCE)
        self.assertNotIn('id="btn-full-read"', INDEX_SOURCE)


if __name__ == "__main__":
    unittest.main()
