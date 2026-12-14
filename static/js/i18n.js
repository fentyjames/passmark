/*
 * i18n extraction anchors.
 *
 * Django's `makemessages -d djangojs` only scans .js FILES — it does not look
 * inside inline <script> blocks or Alpine `x-text` attributes in templates.
 * Several chrome strings live there (the network pill, sync status, theme
 * labels, toasts). Listing those msgids here, in a real .js file, keeps them in
 * the djangojs catalog so the runtime gettext()/ngettext() calls resolve.
 *
 * This function is never executed; it exists purely so the extractor sees the
 * strings. Keep it in sync with the gettext() calls in base.html.
 */
function _alI18nAnchors() {  // eslint-disable-line no-unused-vars
  // Institutions console / directory (recycle bin)
  gettext('Restore %(name)s from the recycle bin?');
  // Network / sync state (navbar pill, sidebar footer, page footer)
  gettext('Online');
  gettext('Offline');
  gettext('Connected');
  gettext('Syncing');
  gettext('Syncing…');
  gettext('Syncing data…');
  // Bandwidth/video-quality pill tooltip (appShell.netTip)
  gettext('Video quality fixed at %s. Click to change it or switch back to Auto.');
  gettext('Data Saver is on: lessons play audio only to save data. Click to change.');
  gettext('Auto: your connection is %(quality)s, so lessons play in %(tier)s. Click to change.');
  gettext('Auto: connection speed not measured yet, so lessons play in %s. Click to change.');
  gettext('excellent');
  gettext('good');
  gettext('moderate');
  gettext('poor');
  gettext('very poor');
  gettext('offline');
  gettext('Offline — cached data');
  gettext('Data synchronized');
  gettext('All data synchronized');
  ngettext('%s change pending', '%s changes pending', 1);

  // Theme picker labels
  gettext('System');
  gettext('Light');
  gettext('Dark');
  gettext('High Contrast');
  gettext('Children');
  gettext('Elderly');
  gettext('Blueberry');
  gettext('Ocean');
  gettext('Jungle');
  gettext('Sunshine');
  gettext('Bubblegum');
  gettext('Galaxy');
  gettext('Savanna');
  gettext('Emerald');

  // Pop-out window controls (chat + AI tutor titlebars)
  gettext('Expand');
  gettext('Minimize');
  gettext('Restore');
  gettext('Maximize');

  // AI tutor window — dynamic bindings (x-text / :data-tip)
  gettext('You');
  gettext('Stop');
  gettext('Read aloud');
  gettext('Read');
  gettext('Record a voice message');
  gettext('Voice input not supported here');

  // Toasts
  gettext('Switched to %s');
  gettext('Back online — syncing');
  gettext('You are offline — cached content is available');

  // Auth pages (login/register inline scripts)
  gettext('Signing in...');
  gettext('Sign in');
  gettext('Invalid credentials. Please try again.');
  gettext('Network error. Please check your connection.');
  gettext('The server could not sign you in just now. Please try again in a moment.');
  gettext('Creating account...');
  gettext('Create account');
  gettext('Registration failed.');
  gettext('Weak');
  gettext('Fair');
  gettext('Good');
  gettext('Strong');

  // dashboard fragment fixes (Slice 1.5)
  ngettext('%s card due', '%s cards due', 1);
  ngettext('%s-day streak', '%s-day streak', 1);
  ngettext('%s student', '%s students', 1);
  // finance: all payments totals
  ngettext('%s payment', '%s payments', 1);
  ngettext('%s new code', '%s new codes', 1);
  gettext('%(used)s of %(total)s');

  // teach/ai_companion.html question generator progress + summary
  ngettext('%(done)s of %(total)s question', '%(done)s of %(total)s questions', 1);
  ngettext('%(n)s question saved to the bank', '%(n)s questions saved to the bank', 1);

  // notif_bell.html formatDate() + context_panel.html timeAgo() (Slice 1.5)
  ngettext('%s minute ago', '%s minutes ago', 1);
  ngettext('%s hour ago', '%s hours ago', 1);

  // dashboard/activity_chart.js bar tooltip (shared /teach/ + /courses/<slug>/analytics/ chart)
  ngettext('%(n)s completion', '%(n)s completions', 1);

  // Course builder readiness badge (templates/teach/builder.html)
  ngettext('%s issue', '%s issues', 1);
}

/*
 * Code Labs IDE (static/js/labs/labs-app.js) — toasts, SweetAlert dialogs and
 * the dynamic label getters (kernelLabel / scopeChip / envLabel / relTime /
 * cmCellLabel). labs-app.js is not scanned by makemessages, so every msgid it
 * passes to gettext()/ngettext()/interpolate() is anchored here.
 */
function _labsI18nAnchors() {  // eslint-disable-line no-unused-vars
  // Kernel status pill (kernelLabel getter)
  gettext('Python kernel: on standby');
  gettext('Starting Python…');
  gettext('Python ready');
  gettext('Running…');
  gettext('Kernel unavailable');
  gettext('Kernel restarted — variables cleared.');
  gettext('Could not grade — run the cell again.');

  // Environment (envLabel) + install/preparation notes
  gettext('Data Science');
  gettext('Machine Learning');
  gettext('NLP');
  gettext('Installing %(pkg)s…');
  gettext('Preparing %(env)s environment (%(pkgs)s)…');
  gettext('Loading dataset “%(name)s”…');

  // Sharing chip (scopeChip) + share flow
  gettext('Public');
  gettext('Private');
  gettext('Course');
  gettext('Choose a course first');
  gettext('Sharing updated');
  gettext('Could not update sharing');
  gettext('Forked — this copy is yours');
  gettext('Could not fork notebook');

  // Relative time (relTime) — both the verbose and the compact forms
  gettext('just now');
  gettext('now');
  ngettext('%(n)s min ago', '%(n)s min ago', 1);
  ngettext('%(n)s h ago', '%(n)s h ago', 1);
  gettext('%(n)sm ago');
  gettext('%(n)sh ago');
  gettext('%(n)sd ago');
  gettext('%(n)smo ago');
  gettext('%(n)sy ago');

  // Version history
  gettext('Version labeled');
  gettext('Label removed');
  gettext('Could not save label');
  gettext('Could not load version');
  gettext('Restore this version?');
  gettext('You have UNSAVED edits — they will be lost. Only the last saved state is kept in history.');
  gettext('Your current saved state stays in history, so this can be undone.');
  gettext('Restore');
  gettext('Restored — previous state saved to history');
  gettext('Could not restore version');

  // Lab assignments (publish + attempt + submit)
  gettext('Pick a course and a due date');
  gettext('Assignment published');
  gettext('Could not publish');
  gettext('Assignment not found');
  gettext('Could not start grading — try again');
  gettext('Grading failed — try again');
  gettext('Submit assignment?');
  gettext('Your notebook and checkpoint results will be graded and recorded. You can resubmit while the assignment is open.');
  gettext('Submit');
  gettext('Submitted — score %(score)s (%(earned)s/%(possible)s pts)');
  gettext('Could not load submission');
  gettext('%(title)s (submission)');

  // Cell comments (cmCellLabel + thread actions)
  gettext('Cell %(n)s');
  gettext('removed cell');
  gettext('Could not post comment');
  gettext('Could not post reply');
  gettext('Could not update thread');
  gettext('Delete this comment?');
  gettext('Replies are removed with it.');
  gettext('Could not delete comment');

  // Notebook CRUD + import/export
  gettext('Untitled notebook');
  gettext('Working offline — notebook will not be saved to server');
  gettext('Notebook created from template');
  gettext('Delete this notebook?');
  gettext('“%(name)s” will be permanently removed. This cannot be undone.');
  gettext('Notebook deleted');
  gettext('Could not delete notebook');
  gettext('Could not save notebook');
  gettext('Not a valid .ipynb file');
  gettext('Imported notebook');
  gettext('Notebook imported');
  gettext('Imported (offline) — not saved to server');
  gettext('Code inserted into the notebook');

  // Cell toolbar + clipboard + run
  gettext('Add a code cell first');
  gettext('Select a code cell to run');
  gettext('Select a cell first');
  gettext('Cell copied');
  gettext('Cell cut');
  gettext('Clipboard is empty');
  gettext('(empty cell)');

  // Inline rename
  gettext('Renamed');
  gettext('Could not rename');

  // Find & Replace
  ngettext('Replaced %(n)s occurrence', 'Replaced %(n)s occurrences', 1);
  gettext('Nothing to replace');

  // Datasets / file explorer
  gettext('File ready at /data/%(name)s');
  gettext('Could not load dataset');
  gettext('File is empty.');
  gettext('Only a header row found.');
  gettext('Could not preview this file.');
  gettext('Preview not available for this file type — download to view.');
  gettext('Choose a file first');
  gettext('File uploaded');
  gettext('Upload failed');
  gettext('Delete this file?');
  gettext('File deleted');
  gettext('Could not delete file');

  // Offline environment precache
  gettext('Plain Python needs no extra download');
  gettext('Offline cache unavailable (service worker not active)');
  gettext('Caching…');
  gettext('Could not read package list');
  gettext('Caching timed out — please try again');
  ngettext('%(n)s file failed to cache', '%(n)s files failed to cache', 1);
  gettext('Available offline ✓');

  // Shared dialog chrome
  gettext('Delete');
  gettext('Cancel');
  gettext('OK');   // AlDialog default confirm label (static/js/al-dialog.js)
  // AlDialog.apiError (static/js/al-dialog.js)
  gettext("You're offline");
  gettext("Couldn't reach the server");
  gettext('Check your connection and try again. Nothing was saved.');
  gettext('Please correct the details below and try again.');
  gettext('Something went wrong. Please try again.');
  gettext("Couldn't save");
  gettext("Couldn't join the course");
  gettext('Delete this resource permanently?');   // static/js/library/manage.js

  // Student dashboard Slice 2 (templates/dashboard/index.html + _course_card.html)
  ngettext('%(done)s / %(total)s lesson', '%(done)s / %(total)s lessons', 1);
  ngettext('%s graded quiz to pass', '%s graded quizzes to pass', 1);
  ngettext('%s assignment to submit', '%s assignments to submit', 1);
  ngettext('%s assignment awaiting grading', '%s assignments awaiting grading', 1);
  gettext('Avg. quiz score %s');
  gettext('Score %s');

  // Student dashboard Slice 3 (templates/dashboard/index.html + courses/list.html)
  ngettext('%s course', '%s courses', 1);
  // Course list: ?mine=enrolled|completed (dashboard chips)
  gettext('Course Catalogue');
  gettext('My enrolled courses');
  gettext('My completed courses');
  // Course page: withdraw
  gettext('Withdraw from this course?');
  gettext('You will lose access to the lessons. Your progress is kept, so you can enrol again later and carry on.');
  gettext('On a paid course your fee account stays open: the finance office decides any refund.');
  gettext('Withdraw');
  gettext('Cancel');
  gettext('Withdrawing…');
  gettext('Withdraw from course');
  gettext('Could not withdraw');
  gettext('Category: %s');
  gettext('Category');
  gettext('Remove category filter: %s');

  // Session console (admin_tools/sessions.html) + "Where you're signed in" (accounts/settings.html)
  ngettext('Page %(page)s of %(pages)s · %(count)s record', 'Page %(page)s of %(pages)s · %(count)s records', 1);
  ngettext('%(n)s record', '%(n)s records', 1);
  ngettext('%(n)s record · %(from)s – %(to)s', '%(n)s records · %(from)s – %(to)s', 1);
  ngettext('Signed out on %s other device', 'Signed out on %s other devices', 1);

  // Lesson player assignment submit (static/js/lessons/player.js)
  gettext('Uploading a file needs a connection. Try again when you are back online.');
  gettext('Could not submit your assignment.');

  // Exam question bank (admin_tools/exam_bank.html): upload preview, generation, simulation test
  gettext('Could not load the exam bank.');
  gettext('Upload failed');
  gettext('Import failed');
  gettext('Upload and read');
  gettext('Upload and read %s files');
  gettext('Uploading %s of %s…');
  gettext('%s of %s files uploaded.');
  gettext('%s of %s generated…');
  ngettext('%s question generated. Review it before publishing.', '%s questions generated. Review them before publishing.', 1);
  ngettext('%s question, %s minutes. Answer it as a student would, then finish to see the mark and the answer key.', '%s questions, %s minutes. Answer them as a student would, then finish to see the marks and the answer key.', 1);
  ngettext('%s question from this paper is left out of the test:', '%s questions from this paper are left out of the test:', 1);
  ngettext('%s question is not answered yet. It will be marked wrong.', '%s questions are not answered yet. They will be marked wrong.', 1);
  gettext('Question %s');
  gettext('Question %s of %s');
  gettext('%s of %s answered');
  gettext('Marked: %s out of %s correct.');
  gettext('Stop the test?');
  gettext('Stop the test');
  gettext('Your answers in this test will be lost.');

  // Upload progress tray (static/js/al-upload.js)
  gettext('%s and %s more');
  gettext('%s h %s min left');
  gettext('%s min %s s left');
  gettext('%s of %s');
  gettext('%s s left');
  gettext('%s uploaded');
  gettext('Cancel upload of %s');
  gettext('Cancelled');
  gettext('Dismiss %s');
  gettext('Done · %s');
  gettext('Done');
  gettext('File');
  gettext('Upload cancelled.');
  gettext('Upload failed');
  gettext('Upload of %s cancelled');
  gettext('Upload of %s failed');
  gettext('Uploaded. Processing on the server…');
  gettext('Uploading %s');
  gettext('Uploading');
  gettext('Uploading…');
  gettext('Uploads');
  gettext("Couldn't reach the server");
  gettext("You're offline");
  // Child PIN sign-in (class cards, join pages, user console)
  gettext('Add at most 60 children at a time.');
  gettext('Ask your teacher to reset your PIN.');
  gettext('Checking...');
  gettext('Continue');
  gettext('Could not join');
  gettext('Could not reach the school server. Check your connection and try again.');
  gettext('Join class');
  gettext('Joining is off');
  gettext('Joining is on');
  gettext('Joining...');
  gettext('No PIN accounts to reset.');
  gettext('One child per line: first name, then last name. Up to 60 at a time.');
  gettext('Remove');
  gettext('Remove this course?');
  gettext('Reset every PIN in this class?');
  gettext('Reset PINs');
  gettext('Reset this PIN?');
  gettext('The old PINs stop working and the children are signed out.');
  gettext('Too many tries. Please wait a few minutes and try again.');
  gettext('Turn down');
  gettext('Turn this child down?');
  gettext('Type the class code your teacher gave you.');
  gettext('You are joining %(class)s at %(school)s.');
  gettext('Class cards');
  gettext('Keep this card safe');
  gettext('PIN');
  gettext('Sign in at');
  gettext('Username');
  ngettext('%s child ready to add.', '%s children ready to add.', 1);
  // Sign-in page (password reset, MFA recovery)
  gettext('Change password');
  gettext('Could not submit request.');
  gettext('If an account exists for that email, your school administrator has been notified on the hub.');
  gettext('Invalid email or verification code.');
  gettext('Request password reset');
  gettext('Resetting password...');
  gettext('Sending request...');
  gettext('The passwords do not match.');
  gettext('Use a recovery code instead');
  gettext('Use your authenticator app instead');
  gettext('Your password has been changed. You can now sign in.');
  // Exam bank background jobs + re-review (templates/admin_tools/exam_bank.html)
  ngettext('Review history (%s entry)', 'Review history (%s entries)', 1);
  ngettext('%s paper', '%s papers', 1);
  // Exam hall (templates/curriculum/_exam_hall.html, static/js/exams/exam-hall.js)
  ngettext('%s past question', '%s past questions', 1);
  ngettext('%s past question · year %s', '%s past questions · year %s', 1);
  ngettext('%s past question · years %s–%s', '%s past questions · years %s–%s', 1);
  ngettext('%s AI practice question', '%s AI practice questions', 1);
  ngettext('%s · %s question', '%s · %s questions', 1);
  ngettext('%s minute left.', '%s minutes left.', 1);
  ngettext('%s minute', '%s minutes', 1);
  gettext('You can finish and submit now.');
  ngettext('%s question in the bank', '%s questions in the bank', 1);
  ngettext('Last read: %s question created', 'Last read: %s questions created', 1);
  ngettext('%s question', '%s questions', 1);
  gettext('Page %s of %s');
  gettext('Scanning page %s of %s with OCR (slow)…');
  gettext('%s of %s done');
  gettext('Done: %s questions found, %s new drafts, %s already in the bank.');
  gettext('Done: %s answered, %s skipped, %s not answered.');
  gettext('Done: AI agrees on %s, disagrees on %s, %s skipped.');
  // Exam hall: access and purchase text (templates/curriculum/_exam_unlock.html, exam-hall.js)
  ngettext('%s exam', '%s exams', 1);
  ngettext('%s day', '%s days', 1);
  // Free exam page (templates/exams/free.html, static/js/exams/exam-free.js)
  ngettext('Resend the code in %s second', 'Resend the code in %s seconds', 1);
  // Exam settings page (templates/admin_tools/exam_settings.html)
  ngettext('%s entry', '%s entries', 1);
  // Exam practice bar + guest daily allowance (templates/curriculum/_exam_focus_bar.html)
  ngettext('%s paper left today', '%s papers left today', 1);
  gettext('Practice opens again in %s');
  ngettext('Guests can practise %s paper a day.', 'Guests can practise %s papers a day.', 1);
}
