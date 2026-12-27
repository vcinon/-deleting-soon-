"""Turns what the user is seeing into a ranked list of likely causes.

A cause is ranked by measured evidence first and by the user's answers second.
There are no percentages, because nothing here could justify one. A check that
can't settle a cause is shown as a hint, never as proof.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import IntEnum

from .model import Finding, Severity, Step, TestResult


class Likelihood(IntEnum):
    RULED_OUT = 0
    POSSIBLE = 1
    SUSPECTED = 2
    FOUND = 3

    @property
    def word(self) -> str:
        return ("Looks fine", "Possible", "Fits your answers", "Evidence found")[self]


@dataclass(frozen=True)
class Cause:
    """`checks` are evidence when they warn, `hints` are only worth mentioning.

    `cleared_by` says what has to be fine before the cause may be called fine: its "checks", its "test" or "both".
    Empty means nothing Triage can measure would settle it.
    """

    id: str
    title: str
    why: str
    checks: tuple[str, ...] = ()
    hints: tuple[str, ...] = ()
    test: str = ""
    cleared_by: str = ""
    steps: tuple[Step, ...] = ()


@dataclass(frozen=True)
class Question:
    text: str
    options: tuple[tuple[str, tuple[str, ...]], ...]


@dataclass(frozen=True)
class Symptom:
    id: str
    title: str
    hint: str
    causes: tuple[str, ...]
    questions: tuple[Question, ...] = ()
    other_pc: bool = False


@dataclass
class Match:
    cause: Cause
    likelihood: Likelihood
    findings: list[Finding] = field(default_factory=list)
    hints: list[Finding] = field(default_factory=list)
    fine: list[Finding] = field(default_factory=list)
    unchecked: list[Finding] = field(default_factory=list)
    answers: list[str] = field(default_factory=list)
    tested: TestResult | None = None
    note: str = ""

    @property
    def reason(self) -> str:
        """One line on why the cause stands where it does. Empty when there is nothing to say."""
        said = "You answered " + " and ".join(f"“{a}”" for a in self.answers) if self.answers else ""
        if self.findings:
            first, more = self.findings[0], len(self.findings) - 1
            words = ": ".join(first.evidence[0]) if first.title == self.cause.title and first.evidence else first.title
            return words + (f", and {more} more" if more else "")
        if self.likelihood == Likelihood.SUSPECTED:
            return f"{said}. {self.hints[0].title}" if self.hints else said
        if said:
            return f"{said}, but what was measured looks fine"
        if self.hints:
            return self.hints[0].title
        if self.likelihood == Likelihood.RULED_OUT:
            return self.fine[0].title if self.fine else ""
        if self.note:
            return self.note
        if self.cause.cleared_by in ("test", "both") and self.tested is None:
            return f"Can't tell without the {TEST_NAMES[self.cause.test]} test"
        if self.unchecked:
            return "Not everything could be measured"
        return "Nothing measured points to this" if self.fine else "Nothing Triage can measure settles this"


CAUSES = {c.id: c for c in (
    Cause("busy", "Something is using the whole processor", "One busy program can slow everything else down.",
          checks=("cpu_load", "runaway"), cleared_by="checks",
          steps=(Step("Look at the Processes page while it's slow and close what you don't need"),
                 Step("If it's an update or a backup, let it finish"))),
    Cause("low_memory", "Not enough memory for what's open",
          "The computer moves data to the drive to make room, and stutters while it does.",
          checks=("memory", "memory_stall", "leak", "oom"), hints=("no_swap",), cleared_by="checks",
          steps=(Step("Close programs and browser tabs you aren't using"),
                 Step("Look at the Memory page while it's slow to see what takes the most"),
                 Step("If this happens on ordinary days, add memory if the model allows it"))),
    Cause("heat", "It is getting too hot", "A hot processor slows down, and switches off if that isn't enough.",
          checks=("heat", "throttle"), test="cpu", cleared_by="both",
          steps=(Step("Stand it on something hard and flat, not on a bed or a lap"),
                 Step("Feel for warm air at the vents. Weak airflow means dust or a failing fan"),
                 Step("Switch it off, unplug it and clean the dust out of the vents and fan"))),
    Cause("drive_failing", "The drive is failing", "A failing drive freezes the system, damages files and gets slower.",
          checks=("smart", "disk_errors", "filesystem", "readonly"), hints=("cable", "lockup"), test="disk", cleared_by="both",
          steps=(Step("Copy anything you can't lose to another drive first"),
                 Step("Then run the drive test, and look at the drive's health on the Storage page"),
                 Step("Replace the drive if its error counts keep growing"))),
    Cause("drive_slow", "The drive can't keep up", "Hard disks and worn SSDs are a common reason for older computers feeling slow.",
          checks=("disk_busy",), test="disk", cleared_by="both",
          steps=(Step("Wait for updates, backups and large copies to finish"),
                 Step("If it's a hard disk, moving to an SSD usually helps more than any other upgrade"))),
    Cause("drive_full", "The drive is full or nearly full",
          "With little space left, updates fail, programs can't save and the computer can slow down.",
          checks=("space", "inodes"), cleared_by="checks",
          steps=(Step("Use “What's taking space” on the Storage page to find the biggest folders"),
                 Step("Empty the trash and remove programs you don't use"))),
    Cause("bad_memory", "The memory or processor is faulty",
          "Faulty memory causes random crashes that never look the same twice. A faulty processor is much rarer.",
          checks=("hardware", "crashes"), test="memory",
          steps=(Step("Turn off any overclock or memory profile (XMP or EXPO) in the BIOS"),
                 Step("Run memtest86+ overnight from a USB stick. It reaches memory that the test here can't"),
                 Step("If the modules can be removed, switch off, unplug, and try with one at a time"))),
    Cause("software", "A program or an update is broken", "If it's always the same program, the hardware is probably fine.",
          checks=("crashes",), hints=("services", "restart"),
          steps=(Step("Update the program, then try reinstalling it"),
                 Step("Look on the Logs page for messages from the moment it crashed"),
                 Step("If it began after an update, go back to the earlier version"))),
    Cause("graphics", "The graphics chip or its driver has a problem",
          "This can cause black screens, glitches and freezes, most often in games.",
          checks=("gpu_hang", "gpu_heat"),
          steps=(Step("Update the system, including the graphics driver"),
                 Step("Connect another screen. If the fault shows there too, it isn't the screen"),
                 Step("Remove any overclock and see whether it still happens"))),
    Cause("power", "The battery or power supply is giving out", "A dip in power switches a computer off instantly, with no message.",
          checks=("battery_wear",), hints=("battery_low", "shutdown"),
          steps=(Step("On a laptop, find out whether it only happens on battery or only when plugged in"),
                 Step("Plug it straight into the wall, without a power strip"),
                 Step("On a desktop, try another power supply. Never open the power supply itself"))),
    Cause("worn_battery", "The battery is worn out", "Batteries lose capacity with age and with every charge.",
          checks=("battery_wear",), cleared_by="checks",
          steps=(Step("See how much charge it still holds on the Battery page"),
                 Step("If a laptop shows no battery at all, it may be dead or disconnected"),
                 Step("If the battery or case is swollen, stop using it and don't charge it"))),
    Cause("charger", "The charger or charging port is faulty", "The battery drains or charges very slowly while plugged in.",
          checks=("battery_low",),
          steps=(Step("Try another charger with the same connector and at least the same wattage"),
                 Step("Move the plug gently. If charging cuts in and out, the port or cable is worn"),
                 Step("If the plug or charger gets very hot or smells burnt, stop using it"))),
    Cause("background", "Something is working in the background", "It keeps the fan running and drains the battery.",
          checks=("cpu_load", "runaway"), cleared_by="checks",
          steps=(Step("Look at the Processes page to see what is working"),
                 Step("Updates and indexing finish by themselves. Leave it plugged in for an hour and look again"))),
    Cause("weak_wifi", "The Wi-Fi signal is weak", "Distance and walls cost speed and cause dropouts.",
          checks=("wifi",), test="network", cleared_by="checks",
          steps=(Step("Move closer to the router and see whether it gets better"),
                 Step("Try a network cable. If that works well, the Wi-Fi is the problem"),
                 Step("Use the 5 GHz network near the router and 2.4 GHz further away"))),
    Cause("no_link", "The link to the router is down or faulty", "Without a working link to the router, nothing else can work.",
          checks=("network", "net_errors"), test="network", cleared_by="checks",
          steps=(Step("Check that Wi-Fi is on and flight mode is off, or that the cable clicks into place"),
                 Step("Forget the Wi-Fi network and join it again"), Step("Restart the router and wait a few minutes"))),
    Cause("isp", "The router or internet provider has a problem", "Then other devices on the same network are affected too.",
          test="network", cleared_by="test",
          steps=(Step("Check whether your phone works on the same Wi-Fi, with mobile data off"),
                 Step("Unplug the router for 30 seconds, then wait a few minutes"),
                 Step("If nothing at home works, ask the provider about an outage"))),
    Cause("dns", "Names of websites can't be looked up", "You're connected, but addresses such as example.com don't resolve.",
          test="network", cleared_by="test",
          steps=(Step("Restart the router, since it usually answers these lookups"), Step("Turn off any VPN or ad blocker and try again"),
                 Step("Set 1.1.1.1 or 9.9.9.9 as the DNS server in the network settings"))),
    Cause("clock_wrong", "The clock is wrong", "Secure websites refuse to load when the date is off.",
          hints=("clock",), cleared_by="checks",
          steps=(Step("Compare the date and time with your phone"), Step("Turn on automatic time in the system settings"),
                 Step("If it's wrong after every start, the small battery on the motherboard is probably flat"))),
    Cause("panel", "The screen itself is damaged", "Dead pixels, lines and stains show up in every program.",
          test="display", cleared_by="test",
          steps=(Step("Take a screenshot and open it on another device. If the marks aren't in it, the screen is at fault"),
                 Step("Connect another screen. If that one is fine, it's the panel or its cable"))),
    Cause("screen_cable", "The screen cable is loose or worn", "The picture flickers or changes when you move the lid or cable.",
          test="display",
          steps=(Step("Move the lid slowly. If the picture changes, the cable in the hinge is probably worn"),
                 Step("On a desktop, swap the cable and try another port"))),
    Cause("keys", "Keys are stuck, dirty or broken", "A stuck key can look like a software fault.", test="keyboard", cleared_by="test",
          steps=(Step("Plug in a USB keyboard. If that one works, the fault is in the built-in one"),
                 Step("Switch off, turn it upside down and shake or blow out the crumbs"))),
    Cause("speakers", "A speaker is broken or muted", "The speaker test plays each side separately.", test="sound", cleared_by="test",
          steps=(Step("Check that the right output is selected and not muted"),
                 Step("Try headphones. If they work, the speakers are at fault"))),
    Cause("fan_noise", "The fan is dirty or its bearing is worn",
          "Dust makes it work harder. Rattling or grinding usually means the bearing.",
          checks=("fan",), hints=("heat",), test="cpu",
          steps=(Step("Switch off and unplug, then blow out the dust while holding the fan still"),
                 Step("If it still rattles, replace the fan"))),
    Cause("clicking", "A hard disk is dying",
          "Repeated clicking can mean that the drive fails to read. Every hour of use can make it worse.",
          hints=("smart", "disk_errors"),
          steps=(Step("Switch the computer off now if the files on it matter"),
                 Step("Ask a data recovery service before trying anything else, or copy what you can and replace the drive"),
                 Step("If it only has an SSD, the clicking comes from a fan or the power supply"))),
    Cause("usb_fault", "A USB port or device is faulty", "One bad device can disturb the others.", checks=("usb",),
          steps=(Step("Plug it straight into the computer with another cable, without a hub"),
                 Step("Unplug everything, then add devices back one at a time"),
                 Step("Try the device on another computer. If it fails there too, the device is broken"))),
    Cause("restart", "An update is waiting for a restart", "Newly connected devices may not work until the computer restarts.",
          checks=("restart",), cleared_by="checks",
          steps=(Step("Restart the computer, then try the device again"),)),
    Cause("no_power", "No power is reaching the computer", "Nothing at all happens when you press the button.",
          steps=(Step("If anything smells burnt, unplug it and don't try again"),
                 Step("Try another wall socket and another charger or power cable"),
                 Step("Laptop: unplug it, hold the power button for 30 seconds, then try with only the charger"),
                 Step("Desktop: check the switch on the back of the power supply"))),
    Cause("post_memory", "The memory is loose or faulty", "A common reason for beeps or a black screen at startup.",
          steps=(Step("Switch it off and unplug it"), Step("Take the memory out and push it back in until it clicks"),
                 Step("Try each module alone, in each slot"))),
    Cause("post_display", "The picture isn't reaching the screen", "The computer runs, but you can't see it.",
          steps=(Step("Shine a torch at the screen. A faint picture means the backlight is broken"),
                 Step("Try another screen and another cable"),
                 Step("On a desktop with a graphics card, plug the screen into the card and not the motherboard"))),
    Cause("post_board", "The motherboard or processor is faulty", "Only likely once power, memory and the screen are ruled out.",
          steps=(Step("Count the beeps or blinks and look the pattern up for that model"),
                 Step("Unplug it and try with only the processor, one memory module and power connected"))),
    Cause("boot_drive", "The system can't start from the drive", "The maker's logo appears, then an error or a black screen.",
          steps=(Step("Unplug USB sticks and memory cards, then try again"),
                 Step("Check in the BIOS that the drive is listed and first in the boot order"),
                 Step("Start from a live USB stick. If that works, copy your files, then repair or reinstall the system"))),
)}

NOT_SURE = ("Not sure", ())
SYMPTOMS = (
    Symptom("slow", "It's slow", "Programs take ages to open",
            ("busy", "low_memory", "drive_slow", "heat", "drive_failing", "drive_full"), (
        Question("When is it slow?", (("All the time", ("drive_slow", "low_memory")), ("After a while", ("heat", "low_memory")),
                                     ("In games or heavy work", ("heat", "busy")),
                                     ("When opening or saving", ("drive_slow", "drive_failing")), NOT_SURE)),
        Question("Does the fan get loud?", (("Yes", ("busy", "heat")), ("No", ("drive_slow",)), NOT_SURE)))),
    Symptom("shuts_off", "It switches off or restarts", "Suddenly, without any warning",
            ("heat", "power", "bad_memory", "drive_failing", "graphics"), (
        Question("When does it happen?", (("Under heavy load", ("heat", "power")), ("On battery only", ("power",)),
                                          ("At random", ("bad_memory", "power")), ("When I move it", ("power",)), NOT_SURE)),
        Question("Is the case hot when it happens?", (("Yes", ("heat",)), ("No", ("power", "bad_memory")), NOT_SURE)))),
    Symptom("freezes", "It freezes", "The picture stays, nothing reacts",
            ("low_memory", "drive_failing", "graphics", "bad_memory", "heat"), (
        Question("Does it recover?", (("After some seconds", ("low_memory", "drive_failing")),
                                         ("No, I have to force it off", ("graphics", "bad_memory")), NOT_SURE)),
        Question("Does the mouse pointer still move?", (("Yes", ("low_memory", "drive_failing")), ("No", ("graphics", "bad_memory")), NOT_SURE)))),
    Symptom("programs_crash", "Programs crash", "Windows vanish or show errors",
            ("software", "low_memory", "bad_memory", "graphics", "drive_full", "drive_failing"), (
        Question("Which programs?", (("Always the same one", ("software",)), ("All sorts", ("bad_memory", "low_memory")),
                                     ("Only games", ("graphics", "software")), NOT_SURE)),)),
    Symptom("hot", "It's hot or loud", "A fan that never rests", ("heat", "background", "fan_noise"), (
        Question("What does it sound like?", (("Rushing air", ("heat", "background")), ("Rattling or grinding", ("fan_noise",)),
                                              ("Silent but hot", ("heat", "fan_noise")), NOT_SURE)),)),
    Symptom("battery", "The battery doesn't last", "Drains fast or won't charge", ("worn_battery", "background", "charger"), (
        Question("What happens?", (("It empties quickly", ("worn_battery", "background")), ("It dies with charge left", ("worn_battery",)),
                                   ("It won't charge", ("charger", "worn_battery")), ("It drains while plugged in", ("charger",)), NOT_SURE)),)),
    Symptom("internet", "The internet is bad", "Slow, dropping out or gone", ("weak_wifi", "no_link", "isp", "dns", "clock_wrong"), (
        Question("Do other devices work?", (("Yes", ("weak_wifi", "no_link", "dns")), ("No, they fail too", ("isp",)), NOT_SURE)),
        Question("What's wrong with it?", (("Nothing loads", ("no_link", "isp", "dns")), ("Only some sites fail", ("dns", "clock_wrong")),
                                          ("It's slow", ("weak_wifi", "isp")), ("It keeps dropping", ("weak_wifi", "isp")), NOT_SURE)))),
    Symptom("storage", "Files or drives", "No space, lost files or save errors",
            ("drive_full", "drive_failing", "clicking", "usb_fault", "restart"), (
        Question("What do you notice?", (("No space left", ("drive_full",)), ("Files are damaged or missing", ("drive_failing",)),
                                         ("The drive clicks", ("clicking", "drive_failing")),
                                         ("An external drive drops out", ("usb_fault",)), NOT_SURE)),)),
    Symptom("screen", "The screen looks wrong", "Flicker, lines, spots or glitches", ("graphics", "panel", "screen_cable"), (
        Question("What does it look like?", (("Fixed spots or lines", ("panel",)), ("Flickers when I move it", ("screen_cable",)),
                                             ("Glitches or black in games", ("graphics",)), NOT_SURE)),)),
    Symptom("input", "Keyboard, sound or USB", "Keys, speakers or devices fail", ("keys", "speakers", "usb_fault", "restart"), (
        Question("Which one?", (("Keyboard", ("keys",)), ("Sound", ("speakers",)), ("A USB device", ("usb_fault",)), NOT_SURE)),)),
    Symptom("wont_start", "Another PC won't start", "Step by step for a dead computer",
            ("no_power", "post_memory", "post_display", "boot_drive", "clicking", "post_board"), (
        Question("What happens when you press the power button?", (
            ("Nothing at all", ("no_power",)), ("It beeps or blinks", ("post_memory", "post_board")),
            ("Fans spin, screen stays black", ("post_display", "post_memory")), ("A logo, then an error", ("boot_drive",)),
            ("It clicks", ("clicking",)), NOT_SURE)),), other_pc=True),
)

TEST_NAMES = {"cpu": "processor", "memory": "memory", "disk": "drive", "network": "network",
              "display": "screen", "keyboard": "keyboard", "sound": "speaker"}

# A failed test can point at different causes, so its headline decides: (test, words, evidence for, hint at).
TEST_MEANINGS = (
    ("cpu", "calculation errors", ("bad_memory",), ()),
    ("cpu", "", ("heat",), ("fan_noise",)),
    ("memory", "", ("bad_memory",), ()),
    ("disk", "free space", ("drive_full",), ()),
    ("disk", "damaged", ("drive_failing",), ()),
    ("disk", "", ("drive_slow",), ("drive_failing",)),
    ("network", "Not connected", ("no_link",), ()),
    ("network", "router answers", ("isp",), ()),
    ("network", "looked up", ("dns",), ()),
    ("network", "", (), ("weak_wifi", "no_link", "isp")),
    ("display", "", (), ("panel", "screen_cable")),
    ("keyboard", "", ("keys",), ()),
    ("sound", "", ("speakers",), ()),
)
NETWORK_TEST_VALID_FOR = 3600


def _concerns(cause_id: str, finding: Finding) -> bool:
    """Some checks report more than one kind of fault, and not every kind concerns the cause."""
    if finding.id == "crashes" and finding.severity > Severity.UNKNOWN:
        return ("different programs" in finding.title) == (cause_id == "bad_memory")
    if finding.id == "battery_low" and cause_id == "charger" and finding.severity > Severity.UNKNOWN:
        return "plugged in" in finding.title
    if finding.id == "battery_wear" and "no battery" in finding.title:
        return False
    return True


def _is_evidence(finding: Finding) -> bool:
    if finding.id == "readonly":
        return finding.severity == Severity.CRIT
    return finding.severity >= (Severity.INFO if finding.id == "usb" else Severity.WARN)


def _test_findings(cause_id: str, tests: dict[str, TestResult]) -> tuple[list[Finding], list[Finding]]:
    evidence, hints = [], []
    for result in tests.values():
        if result.severity < Severity.WARN:
            continue
        points = next((m for m in TEST_MEANINGS if m[0] == result.id and m[1] in result.headline), None)
        if points and cause_id in points[2] + points[3]:
            found = Finding(f"test:{result.id}", result.severity, result.headline, f"From the {TEST_NAMES[result.id]} test you ran.",
                            result.details, page="tests", area="Hardware tests")
            (evidence if cause_id in points[2] else hints).append(found)
    return evidence, hints


def rank(symptom: Symptom, answers: dict[int, int], findings: list[Finding],
         tests: dict[str, TestResult] | None = None, now: float | None = None) -> list[Match]:
    """Orders the symptom's causes. `answers` maps question index to option index."""
    now = now or time.time()
    by_id = {} if symptom.other_pc else {finding.id: finding for finding in findings}
    tests = {} if symptom.other_pc else {
        k: t for k, t in (tests or {}).items() if k != "network" or now - t.ts < NETWORK_TEST_VALID_FOR}
    said: dict[str, list[str]] = {}
    for question, option in sorted(answers.items()):
        title, causes = symptom.questions[question].options[option]
        for cause in causes:
            said.setdefault(cause, []).append(title)

    matches = []
    for order, cause_id in enumerate(symptom.causes):
        cause = CAUSES[cause_id]
        checks = [by_id[i] for i in cause.checks if i in by_id and _concerns(cause_id, by_id[i])]
        extra = [by_id[i] for i in cause.hints if i in by_id and _concerns(cause_id, by_id[i])]
        evidence, hints = _test_findings(cause_id, tests)
        evidence = sorted([f for f in checks if _is_evidence(f)] + evidence, key=lambda f: -f.severity)
        hints = sorted([f for f in checks if f.severity >= Severity.INFO and not _is_evidence(f)]
                       + [f for f in extra if f.severity >= Severity.INFO] + hints, key=lambda f: -f.severity)
        fine = [f for f in checks + extra if f.severity == Severity.OK]
        unchecked = [f for f in checks or extra if f.severity == Severity.UNKNOWN]
        tested, votes = tests.get(cause.test), said.get(cause_id, [])
        if tested and tested.severity == Severity.OK:
            fine.append(Finding(f"test:{tested.id}", Severity.OK, f"{TEST_NAMES[tested.id].capitalize()} test: {tested.headline}"))

        clear = not evidence and not hints and not unchecked and {
            "checks": bool(fine), "test": bool(tested and tested.severity == Severity.OK),
            "both": len(fine) > 1 and bool(tested and tested.severity == Severity.OK)}.get(cause.cleared_by, False)
        likelihood = (Likelihood.FOUND if evidence else Likelihood.SUSPECTED if votes and not clear
                      else Likelihood.RULED_OUT if clear and not votes else Likelihood.POSSIBLE)
        note = ("" if likelihood == Likelihood.RULED_OUT else cause.why.rstrip(".") if symptom.other_pc else
                "Waiting for the first readings" if not findings else
                "You chose to ignore this check" if any(i not in by_id for i in cause.checks) else "")
        severity = max((f.severity for f in evidence), default=Severity.OK)
        matches.append(((-likelihood, -severity, -len(votes), -len(hints), order),
                        Match(cause, likelihood, evidence, hints, fine, unchecked, votes, tested, note)))
    return [match for _, match in sorted(matches, key=lambda m: m[0])]
