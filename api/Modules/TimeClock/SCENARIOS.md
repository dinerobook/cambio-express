# Time clock and Payroll: a shift, case by case, and the test that holds it

> `tests/Modules/TimeClock/test_scenarios_table.py` fails when a test
> named here is gone. **Changing the Time clock page, a punch or a
> Payroll entry: find your row first.**

## The punch page

One screen on the counter, many people. Any number of them can be on the
clock at once; clocking in twice is refused. So the page never keeps a
person picked once their punch is recorded (owner, 2026-12-29), and the
button never turns into its opposite under the finger of somebody who
pressed it. A note is for clocking in or out and belongs to the person
who wrote it; a break takes none.

`File: title` is a page test (`File.test.tsx`).

| What happens | What is right | Test |
|---|---|---|
| Ali is on the clock, Sara comes in the evening | She picks her name and clocks in; Ali stays on the clock | `TimeClock: lets the next person clock in while the first is still on the clock`, `test_status_lists_currently_open_entries` |
| Ali, already on the clock, clocks in again | Refused, his shift stays one | `test_clock_in_twice_for_same_employee_409s` |
| A punch is recorded, from any of the four buttons | The message says who and what; the name and the note are empty again | `TimeClock: lets go of the name and the note once it is recorded` |
| A double click on any of the four | One punch | `TimeClock: does one thing for a double click` |
| A second press while the passkey prompt or the location is still being asked | One punch, one prompt; name and note cannot be changed meanwhile | `TimeClock: takes one press while the passkey prompt is open` |
| Refused, and nothing changed (too far from the store) | The reason is said; the name and the note stay for another try | `TimeClock: keeps the name and the note when nothing was recorded` |
| Recorded, but the answer got lost, and they press again | The name and the note are empty, so the second press undoes nothing and the next person's shift does not carry the note | `TimeClock: does not clock out a person whose clock in was recorded but not answered`, `TimeClock: does not end a break that was started but not answered` |
| Recorded, but the shifts cannot be read again | The name is empty all the same | `TimeClock: lets go of the name when the shifts cannot be read again` |
| The person picked here punches on another screen | The name and the note empty here; picked again, it says where they stand | `TimeClock: lets go of a person whose shift changed on another screen` |
| The page opens on a slow connection | Nobody can be picked before the page knows who is on the clock | `TimeClock: waits for the shifts before a name can be picked` |
| Somebody walks away from the browser's question about the location | After 45 seconds the page says so and can be used again; nothing was recorded | `TimeClock: stops waiting for a location nobody answers` |
| The page is old and the punch is refused for it | The reason is said, also in Spanish, and the name empties | `TimeClock: says in Spanish that the person is already on the clock` |
| Payroll is switched off while a name is picked | The name leaves the list | `TimeClock: reads the people again when a punch is refused` |
| Payroll is off, but the shift is open | They stay until they clock out | `TimeClock: keeps a person who is clocked in until they clock out` |

## One open shift per person
A shift without its end is open. Nobody has two (owner, 2026-12-29):
Payroll could leave a person with a second one, and every punch of
theirs then failed.

| What happens | What is right | Test |
|---|---|---|
| Payroll, New entry without a clock out, for somebody on the clock | Refused, and it says since when they are clocked in; nothing is saved and the form keeps what was typed | `test_payroll_makes_no_second_open_shift`, `AdminTimeClock: says since when they are clocked in when the entry has no clock out` |
| The other shift began at 9 PM in Texas, the next day in UTC | Said as the list shows it, on the store's clock | `AdminTimeClock: says since when they are clocked in when the entry has no clock out` |
| The same entry with its clock out filled in | Saved; they stay on the clock | `test_a_shift_with_its_end_is_added_while_they_are_on_the_clock` |
| Payroll, Edit entry, the clock out of a finished shift is emptied while another is open | Refused; the finished shift is as it was | `test_payroll_opens_no_finished_shift_beside_an_open_one` |
| The same with nothing else open | It is open again | `test_admin_update_can_reopen_closed_entry` |
| The start or the note of the open shift itself is corrected | Saved | `test_the_open_shift_itself_is_still_corrected` |
| Somebody else is on the clock | No reason to refuse | `test_somebody_elses_open_shift_is_no_reason` |
| Two screens open a shift for one person at the same moment | The second waits for the first, then is refused | `test_two_screens_at_the_same_moment_open_one`, `test_the_persons_row_is_locked_on_the_live_database` |
| Two tabs empty the clock out of the same shift at the same moment | It is open; the shift is not its own "other one" | `test_two_tabs_opening_the_same_shift_are_not_each_others_reason` |
| Edit entry is open, the person clocks out meanwhile, and only a note is saved | Their clock out stays: a time is sent only when it was changed in the popup | `AdminTimeClock: opens a shift again only when its clock out is emptied here` |
| A clock in or a clock out is changed in Edit entry | That time is saved, the other keeps its seconds | `AdminTimeClock: prefills the edit form on the store clock and saves only the time changed`, `AdminTimeClock: empties the clock out and moves the clock in when a person does` |
| Two open shifts from before this rule | Either can be corrected on Payroll; Clock out ends the later one, the next Clock out the other | `test_two_open_shifts_from_before_are_closed_one_by_one` |
