# Time clock: the punch page, case by case, and the test that holds it

> `tests/Modules/TimeClock/test_scenarios_table.py` fails when a test
> named here is gone. **Changing the Time clock page or a punch: find
> your row first.**

One screen on the counter, many people. Any number of them can be on the
clock at once; clocking in twice is refused. So the page never keeps a
person picked once their punch is recorded (owner, 2026-12-29), and the
button never turns into its opposite under the finger of somebody who
pressed it. A note is for clocking in or out and belongs to the person
who wrote it; a break takes none.

`TimeClock: title` is a page test (`TimeClock.test.tsx`).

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
