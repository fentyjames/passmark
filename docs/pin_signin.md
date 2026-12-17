# Sign-in for children without email (PIN accounts)

Most primary and junior-secondary children have no email address. A teacher can still get a
whole class signed in: each child gets a **username** and a **6-digit PIN**. Everyone else
(teachers, parents, admins, students with email) signs in exactly as before.

## For teachers

Open **Class groups** (`/teach/class-arms/`) and choose your class.

### Add children
1. Choose **Add children**. Type one child, or paste a list: one child per line, first name
   then last name. Up to 60 at a time.
2. The page shows each child's username and PIN **once**. Leaving the page loses the PINs.
3. Choose **Print class cards** straight away. One card per child (name, class, username,
   PIN, the school's sign-in address). 8 cards fit on an A4 page and read well in black and
   white. Cards can only be printed from this screen; if you leave it, reset the PINs to
   get new ones.

Children are placed in the class and enrolled in every course the class takes.

### Let children join with a class code
1. Switch **Joining** on. The class gets a 6-character code (no 0/O/1/I/L, so it is easy to
   read out). Write it on the board.
2. Children open **Join my class** on the sign-in page, type the code, their name and a PIN
   of their own (twice). They are shown their username in large type: tell them to write it
   down.
3. They then wait. A child who has not been let in sees only a "Your teacher has not let you
   in yet" page: no courses, chat, AI tutor, library or live sessions.
4. In the class page, **Waiting** lists them. **Accept** puts them in the class and
   enrols them in the class courses. **Turn down** deactivates the account; an admin can
   remove it later from the user console. Accepting and turning down happen only here: the
   roster's "add student" refuses a child who is waiting or was turned down.

Once a child has been accepted (or added by a teacher) they stay let in, even if the class
or the school year is later deleted.

You can **regenerate** the code (the old one stops working) or switch joining **off** at any
time. A class holds at most 60 waiting children.

### Class courses
Add or remove courses on the class page. Only published courses from your own school can be
added. A teacher can add or remove only their **own** courses, and only in classes they
manage; school admins can add any course of their school. A course added later is given to
every child already in the class (draft courses are never handed out). Removing a course
leaves existing enrolments in place.

Accepting a child into a class counts as admission to the class courses. If a course is
paid, fees still go through Finance as for any other enrolment, and lessons stay locked
until they are settled.

### Forgotten or lost PINs
- **Reset PIN** on one child, or **Reset PINs** for the whole class. The old PIN stops
  working at once, the child is signed out everywhere and any lockout is cleared. The new
  PIN is shown once, with a print-cards button.
- You can reset only children in classes you manage (you are the class teacher, or you
  teach a course the class takes). School admins can reset children in their own school;
  super admins any.
- On the sign-in page a child who forgot their PIN is told to ask their teacher. A PIN
  child cannot change their PIN themselves ("change password" tells them to ask the teacher).

## For admins

- The user console (`/admin-tools/users/`) shows the username for PIN children, can filter
  by **PIN sign-in**, and has **Reset PIN** under the same rules as above.
- Five wrong PINs lock a child for **15 minutes** (other accounts: 30). A reset unlocks.
- PIN children cannot turn on two-factor authentication.
- PIN children have no real email. Their address is `username@pin.invalid`; the system never
  sends mail to it and the password-reset email skips it. Screens, exports, receipts and chat
  search show the username instead (`User.display_identifier`), including the course
  enrolment list, attendance, assessment scores, portfolios, group members, course analytics
  and its CSV, early warnings and the paper marksheet. New serializers use
  `source='student.display_identifier'`, not `student.email`.
- Anonymising a PIN child also removes their username and PIN sign-in.

## Security rules (for developers)

- PINs are exactly 6 digits. All-same-digit, `123456` and `654321` are refused. They are
  stored only with `set_password`, and never appear in logs, audit rows, `LoginAttempt`,
  serializers (except the one-time reveal response) or `localStorage`.
- Usernames: lowercase `[a-z0-9.]`, 3-30 characters, unique server-wide (case-insensitive).
  Accented names are transliterated; fallback is `student` + digits.
- PIN accounts are always `role='student'`, created in the class's organisation. `role`,
  `status`, `is_staff`, `is_superuser` are never read from a request body.
- Sign-in still mints tokens only through `sessions.open_session()`. A typed username is
  stored on `LoginAttempt` only as an HMAC.
- Signing out, a PIN reset or any revoke also ends the browser's Django session: sign-in
  stores the LoginSession id in the Django session (`al_sid`), and a session whose
  LoginSession has ended is flushed on its next request (pages, DRF session auth,
  WebSockets). An `al_access` cookie whose session has ended never logs the browser in, and
  is cleared with the other sign-in cookies (docs/sign_in_cookies.md).
- Join codes use `ABCDEFGHJKMNPQRSTUVWXYZ23456789`; input is stripped and upper-cased;
  codes are unique among enabled codes. A wrong code gives one generic answer. At most 10
  failed lookups per IP per 600 seconds; the join endpoints use `authentication_classes=[]`.
- A successful join signs the browser in exactly like a password sign-in: it binds the Django
  session (`sessions.bind_django_session`) and sets the HttpOnly sign-in cookies
  (`auth_cookies.set_auth_cookies`; docs/sign_in_cookies.md). On a shared device
  this replaces whoever signed in before, so pages and the waiting gate see the child. Without
  it a previous user's cookie kept pages rendering as them (found in a browser check).
- The waiting gate (`apps/accounts/pin_gate.py`) holds back a PIN child who has never been
  accepted: `User.pin_accepted_at` is null. `place_in_class` sets it the first time the child
  is placed `enrolled`/`repeated`; rejecting never sets it, and deleting class rows never
  clears it. It covers the DRF authentication classes, the page middleware and the Channels
  session and token paths. The API allow-list is `/api/v1/auth/` (except `register/`), the
  whole `/api/v1/join/` prefix, and **GET** `/api/v1/users/me/`.
- All class-children actions go through `apps/curriculum/class_access.py` (who manages a
  class's children, who may reset a PIN, who may link a course: `can_link_course`) and
  `class_enrolment.place_in_class` (the single place that puts a student in a class and
  enrols them in the class's published courses). Roster add, bulk promote (source and
  target), course add/remove, and class update/delete all require
  `class_for_actor_or_404`. Only admins assign or change a class's `class_teacher` (a
  teacher's new class is always their own); only the class teacher or an admin may delete a
  class. Roster add accepts only `role='student'`, refuses `pending`/`rejected` rows, and
  (below admin) refuses a PIN child already `enrolled`/`repeated` in another class: moves go
  through bulk promote or an admin. `place_in_class` with no actor is
  allowed only for `pending`.
- Audit rows go through `audit_chain.record_admin_action`: `PIN_STUDENT_CREATE`,
  `PIN_RESET`, `CLASS_JOIN_ACCEPT`, `CLASS_JOIN_REJECT`, `CLASS_JOIN_CODE`,
  `CLASS_COURSE_ADD`, `CLASS_COURSE_REMOVE`. None contains a PIN.
- Tests: `tests/test_pin_signin_*.py`, `tests/test_pin_waiting_gate.py`,
  `tests/test_class_*.py`, `tests/test_teach_class_children_page.py`.
