'use strict';
// All server and model text is inserted with textContent, never as HTML.

const TEXT = {
  ar: {
    appName: 'مساعد الـ CRM', email: 'الإيميل', password: 'كلمة السر', signIn: 'دخول', signOut: 'خروج', other: 'English',
    assistant: 'المساعد', emails: 'الإيميلات', appointments: 'المواعيد', opportunities: 'الصفقات',
    ask: 'اكتب طلبك', send: 'إرسال', thinking: 'بيفكر…', memory: 'المساعد بيفتكر آخر 6 رسايل، وبيسألك قبل أي تعديل فهمه من سياق الكلام.', newChat: 'محادثة جديدة', doIt: 'نفّذ', dont: 'لا', leftAsIs: 'تمام، ما اتغيّرش حاجة.', understood: 'فهمتها:',
    examples: ['وريني مواعيدي بكرة', 'كام صفقة كسبناها السنة دي؟', 'وريني صفقاتي الـ Won'],
    all: 'الكل', refresh: 'تحديث', empty: 'مفيش نتايج.', more: 'عرض المزيد', loading: 'بيحمّل…', cancel: 'رجوع',
    approve: 'موافقة وإرسال', reject: 'رفض', approveAsk: 'الإيميل ده هيتبعت فعلًا دلوقتي. متأكد؟', rejectAsk: 'ترفض الإيميل ده؟ مش هيتبعت.',
    approved: 'تمت الموافقة، والإرسال بدأ.', rejected: 'الإيميل اترفض.', to: 'إلى',
    complete: 'تم', noShow: 'ماحضرش', completeAsk: 'تسجّل إن الميعاد ده تم؟', noShowAsk: 'تسجّل إن العميل ماحضرش؟', saved: 'اتسجّل.',
    blanks: 'تحذير: فيه فراغات ما اتملتش:', appointment_id: 'رقم الميعاد', lead_id: 'رقم العميل', employee_id: 'رقم الموظف', scheduled_start: 'البداية', scheduled_end: 'النهاية', calendar_sync_status: 'مزامنة التقويم',
    lead: 'العميل', employee: 'الموظف', start: 'البداية', end: 'النهاية', status: 'الحالة', notes: 'ملاحظات', archived: 'مؤرشف',
    external_id: 'الرقم', lead_name: 'العميل', sales_agent: 'المندوب', product: 'المنتج', account: 'الشركة', deal_stage: 'المرحلة', close_date: 'تاريخ الإغلاق', close_value: 'القيمة', of: 'من',
    offline: 'مش قادر أوصل للسيرفر.', expired: 'الجلسة انتهت. سجّل دخولك تاني.', forbidden: 'مش مسموح لك بالعملية دي.', busy: 'طلبات كتير. استنى دقيقة وجرّب تاني.',
    badLogin: 'الإيميل أو كلمة السر غلط.', uncertain: 'النتيجة مش مؤكدة. حدّث القايمة قبل ما تكرر العملية.', modelFailed: 'المساعد ما قدرش يكمّل الطلب.',
    leads: 'العملاء', users: 'المستخدمين', search: 'اسم أو شركة أو إيميل أو تليفون', name: 'الاسم', company: 'الشركة', company_name: 'الشركة', full_name: 'الاسم', phone: 'التليفون', contact: 'التواصل', assigned_employee: 'المسؤول', lastContact: 'آخر تواصل', next_follow_up_at: 'المتابعة الجاية',
    new: 'جديد', contacted: 'تم التواصل', qualified: 'مؤهل', disqualified: 'مستبعد', converted: 'اتحوّل لصفقة', save: 'حفظ', addLead: 'عميل جديد', addUser: 'مستخدم جديد',
    askStatus: 'تغيّر حالة العميل؟', assign: 'تعيين', assignTo: 'الموظف المسؤول', automatic: 'اختيار تلقائي (الأقل شغل)', followUp: 'متابعة', followUpAt: 'ميعاد تجهيز رسالة المتابعة',
    followUpHint: 'المسودة هتستنى موافقتك في صفحة الإيميلات. سيب الميعاد فاضي لإيقاف المتابعة.', role: 'الصلاحية', noEmployee: 'من غير ربط', active: 'مفعّل', inactive: 'موقوف', disable: 'إيقاف', enable: 'تفعيل',
    askDisable: 'توقف الحساب ده؟ هيخرج فورًا.', askEnable: 'تفعّل الحساب ده تاني؟', resetPassword: 'كلمة سر جديدة', changePassword: 'تغيير كلمة السر', currentPassword: 'كلمة السر الحالية', newPassword: 'كلمة السر الجديدة (10 حروف على الأقل)', me: 'إنت',
    admin: 'مدير النظام', sales_manager: 'مدير مبيعات', sales_agent_role: 'مندوب مبيعات', employee_role: 'موظف (من غير صلاحيات)',
    errors: {
      'A lead must have an email or phone number.': 'لازم إيميل أو رقم تليفون.', 'A lead with this email or phone already exists.': 'فيه عميل متسجّل بنفس الإيميل أو التليفون.', 'Lead is already assigned.': 'العميل متعيّن لموظف بالفعل.',
      'This lead cannot get automatic follow-ups: it needs an email address and must be an open, recent lead.': 'العميل ده مالوش متابعة تلقائية: لازم يكون له إيميل، ومفتوح، ومش قديم.', 'The follow-up must be in the future.': 'اختار ميعاد جاي.',
      'The password must have at least 10 characters.': 'كلمة السر لازم تكون 10 حروف على الأقل.', 'The password is too easy to guess.': 'كلمة السر سهلة التخمين.', 'The current password is wrong.': 'كلمة السر الحالية غلط.',
      'Choose a password different from the current one.': 'اختار كلمة سر مختلفة عن الحالية.', 'An account with this email already exists.': 'فيه حساب بنفس الإيميل.', 'This employee already has an account.': 'الموظف ده له حساب بالفعل.',
      'A sales agent account must be linked to an employee.': 'حساب المندوب لازم يتربط بموظف.', 'Enter a valid email address.': 'اكتب إيميل صحيح.', 'You cannot do this to your own account.': 'مينفعش تعمل كده لحسابك إنت.',
      'The assigned sales agent already has an appointment during this time.': 'الموظف عنده ميعاد تاني في الوقت ده.', 'Appointment must be scheduled in the future.': 'اختار ميعاد جاي.', 'Product not found.': 'المنتج مش موجود.',
      'Previous calendar synchronization must be completed before starting a new operation.': 'التقويم لسه بيتحدّث. استنى شوية وجرّب تاني.', 'The value of a won deal must be more than zero.': 'قيمة الصفقة لازم تكون أكبر من صفر.', 'Enter the value of the deal.': 'اكتب قيمة الصفقة.',
      'This draft was edited after you opened it. Read it again first.': 'المسودة اتعدّلت بعد ما فتحتها. اقراها تاني الأول.', 'Email state changed; reload before retrying.': 'حالة الإيميل اتغيّرت. حدّث الصفحة وجرّب تاني.',
      'An employee with this name already exists. Choose them from the list.': 'فيه موظف بنفس الاسم. اختاره من القايمة.', 'Choose an employee or add a new one, not both.': 'اختار موظف من القايمة أو اكتب اسم جديد، مش الاتنين.', 'An email to this lead is waiting for approval. Approve or reject it first.': 'فيه إيميل للعميل ده مستني موافقة. وافق عليه أو ارفضه الأول.', 'Lead name cannot be empty.': 'اكتب اسم العميل.', 'This product already exists.': 'المنتج ده موجود بالفعل.',
      'Lead has already been converted.': 'العميل اتحوّل لصفقة بالفعل.',
    },
    home: 'الرئيسية', needsYou: 'محتاج منك', nothingWaiting: 'مفيش حاجة مستنياك.', todayAppointments: 'مواعيد النهارده', noneToday: 'مفيش مواعيد النهارده.', monthDeals: 'الصفقات', openDeals: 'مفتوحة', wonMonth: 'مكسوبة الشهر ده', wonValue: 'قيمتها', lostMonth: 'خسرانة الشهر ده',
    pending_emails: 'إيميلات مستنية موافقة', appointments_to_close: 'مواعيد خلصت ومحتاجة نتيجة', due_follow_ups: 'متابعات ميعادها جه', new_leads: 'عملاء جداد', failed_emails: 'إيميلات فشلت آخر 7 أيام', calendar_problems: 'مواعيد مزامنتها فشلت', unassigned_leads: 'عملاء مؤهلين من غير موظف',
    systemStatus: 'حالة النظام', healthy: 'شغال', down: 'واقف', warning: 'محتاج مراجعة', monitorOff: 'برنامج المراقبة واقف، فحالة النظام مش معروفة.', crm: 'الـ CRM', n8n: 'الأتمتة (n8n)', ollama: 'المساعد (Ollama)', local_backup: 'النسخ الاحتياطي',
    due: 'متابعتهم النهارده', unassigned: 'مؤهلين من غير موظف', editLead: 'تعديل بيانات العميل', reactivate: 'رجّعه', editHint: 'لو غيّرت الإيميل، المسودات اللي مستنية موافقة هتتحوّل للإيميل الجديد.',
    rewrite: 'اكتبه تاني كمسودة', accounts: 'الحسابات', employees: 'الموظفين', office: 'المكتب', open_leads: 'عملاء مفتوحين', upcoming_appointments: 'مواعيد جاية', leftWork: 'ساب الشغل', backToWork: 'رجع الشغل',
    askLeft: 'مش هيتوزّع عليه عملاء جداد. اللي معاه دلوقتي هيفضل باسمه لحد ما تنقله، وحسابه بيتوقف من قايمة الحسابات.', askBack: 'يرجع يستلم عملاء جداد؟', addProduct: 'منتج جديد', price: 'السعر', manager: 'مدير',
    book: 'ميعاد', bookTitle: 'حجز ميعاد', minutes: 'المدة', minute: 'دقيقة', reschedule: 'تغيير الميعاد', cancelAppointment: 'إلغاء الميعاد', cancelAsk: 'تلغي الميعاد ده؟ هيتشال من التقويم كمان.',
    calendarHint: 'هيتضاف لتقويم Google تلقائيًا.', calendarLater: 'اتسجّل، بس التقويم ما اتحدّثش لسه. تابع حالة المزامنة في صفحة المواعيد.', syncing: 'التقويم لسه بيتحدّث', syncFailed: 'تحديث التقويم فشل وبيتعاد لوحده',
    deal: 'صفقة', dealTitle: 'تحويل لصفقة', accountHint: 'الشركة اختيارية. لو اسمها مش موجود في القايمة هتتضاف كشركة جديدة.', dealCreated: 'الصفقة اتعملت برقم',
    Prospecting: 'بداية', Engaging: 'تفاوض', Won: 'مكسوبة', Lost: 'خسرانة', reopen: 'إعادة فتح', wonTitle: 'قفل الصفقة كمكسوبة', askStage: 'تغيّر مرحلة الصفقة؟', askReopen: 'تفتح الصفقة تاني؟ قيمة وتاريخ الإغلاق هيتمسحوا.', searchDeals: 'رقم أو شركة أو منتج أو مندوب',
    write: 'إيميل', writeTitle: 'إيميل جديد', subject: 'العنوان', body: 'النص', draftHint: 'هيتحفظ كمسودة تستنى الموافقة في صفحة الإيميلات. مش هيتبعت دلوقتي.', edit: 'تعديل', draftSaved: 'المسودة اتحفظت في صفحة الإيميلات.',
    newEmployee: 'أو اكتب اسم موظف جديد',
    pending_approval: 'مستني موافقة', sending: 'بيتبعت', sent: 'اتبعت', failed: 'فشل', rejected_status: 'مرفوض', approved_status: 'موافق عليه',
    scheduled: 'محجوز', completed: 'تم', cancelled: 'ملغي', no_show: 'ماحضرش',
  },
  en: {
    appName: 'CRM Assistant', email: 'Email', password: 'Password', signIn: 'Sign in', signOut: 'Sign out', other: 'عربي',
    assistant: 'Assistant', emails: 'Emails', appointments: 'Appointments', opportunities: 'Deals',
    ask: 'Type your request', send: 'Send', thinking: 'Thinking…', memory: 'The assistant remembers the last 6 messages and asks before any change it worked out from the conversation.', newChat: 'New conversation', doIt: 'Do it', dont: 'No', leftAsIs: 'OK, nothing was changed.', understood: 'Understood as:',
    examples: ['What appointments do I have tomorrow?', 'How many deals did we win this year?', 'Show me my won opportunities'],
    all: 'All', refresh: 'Refresh', empty: 'Nothing here.', more: 'Show more', loading: 'Loading…', cancel: 'Back',
    approve: 'Approve and send', reject: 'Reject', approveAsk: 'This email will really be sent now. Are you sure?', rejectAsk: 'Reject this email? It will not be sent.',
    approved: 'Approved; sending has started.', rejected: 'Email rejected.', to: 'To',
    complete: 'Completed', noShow: 'No-show', completeAsk: 'Mark this appointment as completed?', noShowAsk: 'Mark the client as a no-show?', saved: 'Saved.',
    blanks: 'Warning: unfilled blanks:', appointment_id: 'Appointment', lead_id: 'Lead', employee_id: 'Employee', scheduled_start: 'Start', scheduled_end: 'End', calendar_sync_status: 'Calendar sync',
    lead: 'Lead', employee: 'Employee', start: 'Start', end: 'End', status: 'Status', notes: 'Notes', archived: 'Archived',
    external_id: 'ID', lead_name: 'Client', sales_agent: 'Sales agent', product: 'Product', account: 'Account', deal_stage: 'Stage', close_date: 'Close date', close_value: 'Value', of: 'of',
    offline: 'Cannot reach the server.', expired: 'Your session has ended. Sign in again.', forbidden: 'You are not allowed to do this.', busy: 'Too many requests. Wait a minute and try again.',
    badLogin: 'Wrong email or password.', uncertain: 'The outcome is uncertain. Refresh the list before trying again.', modelFailed: 'The assistant could not finish this request.',
    leads: 'Leads', users: 'Users', search: 'Name, company, email or phone', name: 'Name', company: 'Company', company_name: 'Company', full_name: 'Name', phone: 'Phone', contact: 'Contact', assigned_employee: 'Assigned to', lastContact: 'Last contact', next_follow_up_at: 'Next follow-up',
    new: 'New', contacted: 'Contacted', qualified: 'Qualified', disqualified: 'Disqualified', converted: 'Converted', save: 'Save', addLead: 'New lead', addUser: 'New user',
    askStatus: 'Change the status of this lead?', assign: 'Assign', assignTo: 'Assigned employee', automatic: 'Choose automatically (least busy)', followUp: 'Follow-up', followUpAt: 'When to prepare the follow-up draft',
    followUpHint: 'The draft will wait for your approval on the Emails page. Leave the date empty to stop following up.', role: 'Role', noEmployee: 'Not linked', active: 'Active', inactive: 'Disabled', disable: 'Disable', enable: 'Enable',
    askDisable: 'Disable this account? It is signed out at once.', askEnable: 'Enable this account again?', resetPassword: 'New password', changePassword: 'Change password', currentPassword: 'Current password', newPassword: 'New password (at least 10 characters)', me: 'You',
    admin: 'Administrator', sales_manager: 'Sales manager', sales_agent_role: 'Sales agent', employee_role: 'Employee (no access)', errors: {},
    home: 'Home', needsYou: 'Needs you', nothingWaiting: 'Nothing is waiting for you.', todayAppointments: "Today's appointments", noneToday: 'No appointments today.', monthDeals: 'Deals', openDeals: 'Open', wonMonth: 'Won this month', wonValue: 'Their value', lostMonth: 'Lost this month',
    pending_emails: 'Emails waiting for approval', appointments_to_close: 'Finished appointments without a result', due_follow_ups: 'Follow-ups due', new_leads: 'New leads', failed_emails: 'Emails that failed in the last 7 days', calendar_problems: 'Appointments that failed to sync', unassigned_leads: 'Qualified leads without an employee',
    systemStatus: 'System status', healthy: 'Working', down: 'Down', warning: 'Needs a look', monitorOff: 'The monitor is not running, so the system status is unknown.', crm: 'CRM', n8n: 'Automation (n8n)', ollama: 'Assistant (Ollama)', local_backup: 'Backup',
    due: 'Follow-up due today', unassigned: 'Qualified, no employee', editLead: 'Edit lead', reactivate: 'Reopen', editHint: 'If you change the email address, drafts that wait for approval move to the new address.',
    rewrite: 'Write again as a draft', accounts: 'Accounts', employees: 'Employees', office: 'Office', open_leads: 'Open leads', upcoming_appointments: 'Upcoming appointments', leftWork: 'Has left', backToWork: 'Is back',
    askLeft: 'They get no new leads. What they have now stays theirs until you move it, and their account is disabled from the accounts list.', askBack: 'Should they get new leads again?', addProduct: 'New product', price: 'Price', manager: 'Manager',
    book: 'Appointment', bookTitle: 'Book an appointment', minutes: 'Duration', minute: 'minutes', reschedule: 'Reschedule', cancelAppointment: 'Cancel appointment', cancelAsk: 'Cancel this appointment? It is removed from the calendar too.',
    calendarHint: 'It is added to Google Calendar automatically.', calendarLater: 'Saved, but the calendar is not updated yet. Check its sync state on the Appointments page.', syncing: 'Calendar is still updating', syncFailed: 'Calendar update failed; it is retried automatically',
    deal: 'Deal', dealTitle: 'Convert to a deal', accountHint: 'The company is optional. A name that is not in the list is added as a new company.', dealCreated: 'Deal created:',
    reopen: 'Reopen', wonTitle: 'Close the deal as won', askStage: 'Change the stage of this deal?', askReopen: 'Reopen this deal? Its closing value and date are cleared.', searchDeals: 'ID, company, product or agent',
    write: 'Email', writeTitle: 'New email', subject: 'Subject', body: 'Text', draftHint: 'It is saved as a draft that waits for approval on the Emails page. Nothing is sent now.', edit: 'Edit', draftSaved: 'The draft is saved on the Emails page.',
    newEmployee: 'Or type the name of a new employee',
    pending_approval: 'Waiting for approval', sending: 'Sending', sent: 'Sent', failed: 'Failed', rejected_status: 'Rejected', approved_status: 'Approved',
    scheduled: 'Scheduled', completed: 'Completed', cancelled: 'Cancelled', no_show: 'No-show',
  },
};
const VIEWS = { home: showHome, assistant: showAssistant, leads: showLeads, emails: showEmails, appointments: showAppointments, opportunities: showOpportunities, users: showUsers };
const PAGE = 25;

const $ = (id) => document.getElementById(id);
let lang = localStorage.getItem('crm-lang') === 'en' ? 'en' : 'ar';
let current = 'home';
let wanted = ''; // The filter a link on the home page asked for.
let me = {};
let chat = savedChat();
let generation = 0; // Drops answers that arrive after the user moved on.
const t = (key) => TEXT[lang][key] ?? key;
const statusText = (value) => TEXT[lang][value + '_status'] ?? t(value);

function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children.filter((child) => child != null));
  return node;
}

class ApiError extends Error { constructor(status, message) { super(message); this.status = status; } }

async function api(path, { method = 'GET', body } = {}) {
  const token = sessionStorage.getItem('crm-token');
  let response;
  try {
    response = await fetch(path, {
      method,
      headers: { ...(token && { Authorization: 'Bearer ' + token }), ...(body && { 'Content-Type': 'application/json' }) },
      body: body && JSON.stringify(body),
    });
  } catch { throw new ApiError(0, t('offline')); }
  const data = await response.json().catch(() => ({}));
  if (response.ok) return data;
  if (response.status === 401 && token) { signOut(t('expired')); throw new ApiError(401, t('expired')); }
  const known = { 401: t('badLogin'), 403: t('forbidden'), 429: t('busy'), 502: t('uncertain') };
  throw new ApiError(response.status, known[response.status] ?? (typeof data.detail === 'string' ? t('errors')[data.detail] ?? data.detail : 'HTTP ' + response.status));
}

function notify(message, kind = 'bad') {
  $('notice').textContent = message;
  $('notice').className = 'notice ' + kind;
  $('notice').hidden = !message;
}

function confirmAction(message, action) {
  return new Promise((resolve) => {
    $('confirm-text').textContent = message;
    $('confirm-yes').textContent = action;
    const finish = (answer) => { $('confirm').close(); resolve(answer); };
    $('confirm-yes').onclick = () => finish(true);
    $('confirm-no').onclick = () => finish(false);
    $('confirm').oncancel = () => resolve(false); // Escape
    $('confirm').showModal();
    $('confirm-no').focus();
  });
}

/** Ask for a few values, keep the dialog open until submit(values) succeeds. */
function formDialog({ title, hint, fields, submit }) {
  const lists = [];
  const inputs = Object.fromEntries(fields.map(({ name, options, suggestions, value = '', label, ...props }) => {
    const input = options ? el('select', {}, ...options.map(([key, text]) => el('option', { value: key, textContent: text }))) : el(props.type === 'textarea' ? 'textarea' : 'input', { dir: 'auto', autocomplete: 'off' });
    for (const [key, setting] of Object.entries(props)) if (key !== 'type' || props.type !== 'textarea') input[key] = setting;
    input.value = value;
    if (suggestions) {
      input.setAttribute('list', 'list-' + name);
      lists.push(el('datalist', { id: 'list-' + name }, ...suggestions.map((text) => el('option', { value: text }))));
    }
    return [name, input];
  }));
  const error = el('p', { className: 'error' });
  error.setAttribute('role', 'alert');
  const save = el('button', { className: 'primary', textContent: t('save') });
  const close = el('button', { type: 'button', textContent: t('cancel') });
  const form = el('form', { className: 'stack' }, el('h2', { textContent: title }), ...fields.map(({ name, label }) => el('label', {}, el('span', { textContent: label }), inputs[name])),
    hint ? el('p', { className: 'muted', textContent: hint }) : null, error, el('div', { className: 'row' }, save, close), ...lists);
  const dialog = el('dialog', { className: 'form' }, form);
  close.onclick = () => dialog.close();
  dialog.onclose = () => dialog.remove();
  form.onsubmit = async (event) => {
    event.preventDefault();
    save.disabled = true;
    error.textContent = '';
    try {
      await submit(Object.fromEntries(Object.entries(inputs).map(([name, input]) => [name, input.value])));
      dialog.close();
    } catch (problem) { error.textContent = problem.message; } finally { save.disabled = false; }
  };
  document.body.append(dialog);
  dialog.showModal();
}

const when = (value) => value ? new Date(value).toLocaleString(lang === 'ar' ? 'ar-EG-u-nu-latn' : 'en-GB', { dateStyle: 'medium', timeStyle: 'short' }) : '';

function table(columns, rows) {
  return el('div', { className: 'scroll' }, el('table', {},
    el('thead', {}, el('tr', {}, ...columns.map(([title]) => el('th', { textContent: title })))),
    el('tbody', {}, ...rows.map((row) => el('tr', {}, ...columns.map(([, cell]) => {
      const value = cell(row);
      return value instanceof Node ? el('td', {}, value) : el('td', { textContent: value ?? '', dir: 'auto' });
    }))))));
}

/** Local time, in the form a datetime-local field needs. */
const localInput = (date) => new Date(date - date.getTimezoneOffset() * 6e4).toISOString().slice(0, 16);

/** Book or move an appointment; the server checks the rules and starts the calendar update. */
function appointmentForm({ title, path, extra = {}, start, minutes = 30, notes = '', reload }) {
  const lengths = [...new Set([15, 30, 45, 60, 90, 120, minutes])].sort((a, b) => a - b);
  formDialog({
    title, hint: t('calendarHint'),
    fields: [{ name: 'start', label: t('start'), type: 'datetime-local', required: true, value: localInput(start) },
      { name: 'minutes', label: t('minutes'), options: lengths.map((value) => [String(value), `${value} ${t('minute')}`]), value: String(minutes) },
      { name: 'notes', label: t('notes'), type: 'textarea', maxLength: 5000, value: notes }],
    submit: async (values) => {
      const from = new Date(values.start);
      const saved = await api(path, { method: 'POST', body: { ...extra, scheduled_start: from.toISOString(), scheduled_end: new Date(+from + values.minutes * 6e4).toISOString(), notes: values.notes.trim() } });
      notify(t(saved.calendar_started ? 'saved' : 'calendarLater'), saved.calendar_started ? 'good' : 'bad');
      reload();
    },
  });
}

function emailForm({ title, path, extra = {}, subject = '', body = '', done }) {
  formDialog({
    title, hint: t('draftHint'),
    fields: [{ name: 'subject', label: t('subject'), required: true, maxLength: 500, value: subject }, { name: 'body', label: t('body'), type: 'textarea', required: true, maxLength: 20000, rows: 10, value: body }],
    submit: async (values) => { await api(path, { method: 'POST', body: { ...extra, ...values } }); done(); },
  });
}

/** A filterable, paged list. load(offset, filter) returns {items, total?}. */
function listView({ filters, initial, load, render, search = '', add }) {
  const select = el('select', { ariaLabel: t('status') }, ...filters.map(([value, label]) => el('option', { value, textContent: label })));
  select.value = wanted || initial;
  const words = search ? el('input', { type: 'search', maxLength: 100, placeholder: t(search), ariaLabel: t(search), dir: 'auto' }) : null;
  const count = el('span', { className: 'muted' });
  const holder = el('div', { className: 'stack' });
  const more = el('button', { textContent: t('more'), hidden: true });
  const refresh = el('button', { textContent: t('refresh') });
  let items = [];
  let request = 0;
  async function fetchPage(reset) {
    const mine = ++request;
    const started = generation;
    if (reset) { items = []; holder.replaceChildren(el('p', { className: 'muted', textContent: t('loading') })); }
    more.disabled = true;
    try {
      const page = await load(items.length, select.value, words?.value.trim() ?? '');
      if (mine !== request || started !== generation) return;
      items = items.concat(page.items);
      holder.replaceChildren(items.length ? render(items, () => fetchPage(true)) : el('p', { className: 'muted', textContent: t('empty') }));
      count.textContent = page.total == null ? '' : `${items.length} ${t('of')} ${page.total}`;
      more.hidden = page.total == null ? page.items.length < PAGE : items.length >= page.total;
    } catch (error) {
      if (mine !== request || started !== generation) return;
      if (reset) holder.replaceChildren();
      notify(error.message);
    } finally { more.disabled = false; }
  }
  select.onchange = () => { notify(''); fetchPage(true); };
  refresh.onclick = () => { notify(''); fetchPage(true); };
  let typing;
  if (words) words.oninput = () => { clearTimeout(typing); const started = generation; typing = setTimeout(() => { if (started === generation) fetchPage(true); }, 350); };
  const create = add ? el('button', { className: 'primary', textContent: add.label, onclick: () => add.open(() => fetchPage(true)) }) : null;
  more.onclick = () => fetchPage(false);
  $('view').replaceChildren(el('div', { className: 'row' }, words ? el('div', { className: 'grow' }, words) : null, filters.length ? select : null, refresh, ...(add ? [create] : []), count), holder, more);
  fetchPage(true);
}

/** Confirm, run once, report, then reload so the screen shows the server's state. */
async function act(buttons, question, label, path, success, reload, body) {
  if (!await confirmAction(question, label)) return;
  const started = generation;
  buttons.forEach((button) => { button.disabled = true; });
  let message = success;
  let kind = 'good';
  try { await api(path, { method: 'POST', body }); } catch (error) { message = error.message; kind = 'bad'; if (error.status === 401) return; }
  if (started !== generation) return;
  notify(message, kind);
  reload();
}

/** What waits for this user today; every number opens the list behind it. */
async function showHome() {
  const started = generation;
  const links = { pending_emails: ['emails', 'pending_approval'], appointments_to_close: ['appointments', 'scheduled'], due_follow_ups: ['leads', 'due'], new_leads: ['leads', 'new'], unassigned_leads: ['leads', 'unassigned'],
    failed_emails: ['emails', 'failed'], calendar_problems: ['appointments', ''] };
  $('view').replaceChildren(el('p', { className: 'muted', textContent: t('loading') }));
  let data;
  try { data = await api('/dashboard'); } catch (error) { if (started === generation) { $('view').replaceChildren(); notify(error.message); } return; }
  if (started !== generation) return;
  const section = (title, ...content) => el('section', { className: 'card stack' }, el('h2', { textContent: title }), ...content);
  const waiting = Object.entries(links).filter(([name]) => data.counts[name]);
  const number = (value, label) => el('div', { className: 'figure' }, el('strong', { textContent: Number(value).toLocaleString('en-US') }), el('span', { className: 'muted', textContent: label }));
  $('view').replaceChildren(
    section(t('needsYou'), waiting.length ? el('div', { className: 'figures' }, ...waiting.map(([name, [view, filter]]) => {
      const button = number(data.counts[name], t(name));
      return el('button', { onclick: () => show(view, filter) }, ...button.childNodes);
    })) : el('p', { className: 'muted', textContent: t('nothingWaiting') })),
    section(t('todayAppointments'), data.today.length ? table([[t('start'), (row) => when(row.scheduled_start)], [t('end'), (row) => when(row.scheduled_end)], [t('lead'), (row) => row.lead_name], [t('employee'), (row) => row.employee_name]], data.today)
      : el('p', { className: 'muted', textContent: t('noneToday') })),
    section(t('monthDeals'), el('div', { className: 'figures' }, number(data.deals.open, t('openDeals')), number(data.deals.won_this_month, t('wonMonth')), number(data.deals.won_value_this_month, t('wonValue')), number(data.deals.lost_this_month, t('lostMonth')))));
  if (me.role !== 'admin') return;
  let status;
  try {
    const { services } = await api('/operations/health-status');
    status = el('div', { className: 'row' }, ...Object.entries(services).map(([name, { status: state }]) => el('span', { className: 'badge ' + (state === 'healthy' ? 'ok' : 'problem'), textContent: `${t(name)}: ${t(state === 'healthy' || state === 'down' ? state : 'warning')}` })));
  } catch { status = el('p', { className: 'error', textContent: t('monitorOff') }); }
  if (started === generation) $('view').append(section(t('systemStatus'), status));
}

const leadFields = (lead = {}) => [{ name: 'full_name', label: t('name'), required: true, maxLength: 255, value: lead.full_name ?? '' }, { name: 'email', label: t('email'), type: 'email', maxLength: 255, value: lead.email ?? '' }, { name: 'phone', label: t('phone'), type: 'tel', maxLength: 50, value: lead.phone ?? '' },
  { name: 'company_name', label: t('company'), maxLength: 255, value: lead.company_name ?? '' }, { name: 'notes', label: t('notes'), type: 'textarea', maxLength: 5000, value: lead.notes ?? '' }];
const trimmed = (values) => Object.fromEntries(Object.entries(values).map(([key, value]) => [key, value.trim() || null]));

function showLeads() {
  const done = (reload) => { notify(t('saved'), 'good'); reload(); };
  const openAssign = async (lead, reload) => {
    let staff;
    try { staff = (await api('/employees')).items; } catch (error) { notify(error.message); return; }
    formDialog({
      title: `${t('assign')} · ${lead.full_name}`,
      fields: [{ name: 'employee_name', label: t('assignTo'), options: [...(lead.assigned_employee_id ? [] : [['', t('automatic')]]), ...staff.map(({ name }) => [name, name])], value: lead.assigned_employee ?? '' }],
      submit: async (values) => { await api(`/leads/${lead.id}/assign`, { method: 'POST', body: { employee_name: values.employee_name || null } }); done(reload); },
    });
  };
  const openFollowUp = (lead, reload) => {
    const next = lead.next_follow_up_at ? new Date(lead.next_follow_up_at) : new Date(Date.now() + 3 * 864e5);
    if (!lead.next_follow_up_at) next.setHours(9, 0, 0, 0);
    formDialog({
      title: `${t('followUp')} · ${lead.full_name}`, hint: t('followUpHint'),
      fields: [{ name: 'at', label: t('followUpAt'), type: 'datetime-local', value: localInput(next) }],
      submit: async ({ at }) => { await api(`/leads/${lead.id}/follow-up`, { method: 'POST', body: { at: at ? new Date(at).toISOString() : null } }); done(reload); },
    });
  };
  const openDeal = async (lead, reload) => {
    let choices;
    try { choices = await api('/opportunities/choices'); } catch (error) { notify(error.message); return; }
    const known = lead.company_name && choices.accounts.find((name) => name.toLowerCase() === lead.company_name.trim().toLowerCase());
    formDialog({
      title: `${t('dealTitle')} · ${lead.full_name}`, hint: t('accountHint'),
      fields: [{ name: 'product_name', label: t('product'), options: choices.products.map((name) => [name, name]), value: choices.products[0] },
        { name: 'account_name', label: t('account'), suggestions: choices.accounts, maxLength: 200, value: known ?? lead.company_name ?? '' }],
      submit: async (values) => {
        const deal = await api(`/leads/${lead.id}/convert`, { method: 'POST', body: { product_name: values.product_name, account_name: values.account_name.trim() || null, create_account: true } });
        notify(`${t('dealCreated')} ${deal.external_id}`, 'good');
        reload();
      },
    });
  };
  const openBooking = (lead, reload) => {
    const start = new Date(Date.now() + 864e5);
    start.setHours(12, 0, 0, 0);
    appointmentForm({ title: `${t('bookTitle')} · ${lead.full_name}`, path: '/appointments', extra: { lead_id: lead.id }, start, reload });
  };
  const openEmail = (lead) => emailForm({ title: `${t('writeTitle')} · ${lead.full_name}`, path: '/emails', extra: { lead_id: lead.id }, done: () => notify(t('draftSaved'), 'good') });
  listView({
    search: 'search',
    add: { label: t('addLead'), open: (reload) => formDialog({
      title: t('addLead'),
      fields: leadFields(),
      submit: async (values) => { await api('/leads', { method: 'POST', body: trimmed(values) }); done(reload); },
    }) },
    filters: [['', t('all')], ...['new', 'contacted', 'qualified', 'disqualified', 'converted', 'due', ...(me.role === 'sales_agent' ? [] : ['unassigned'])].map((value) => [value, t(value)])],
    initial: '',
    load: (offset, status, words) => api(`/leads?limit=${PAGE}&offset=${offset}${status && (status === 'due' || status === 'unassigned' ? '&only=' : '&status=') + status}${words && '&search=' + encodeURIComponent(words)}`),
    render: (items, reload) => table([
      ['#', (lead) => lead.id], [t('name'), (lead) => lead.full_name], [t('company'), (lead) => lead.company_name],
      [t('contact'), (lead) => el('div', { className: 'stack tight' }, ...[lead.email, lead.phone].filter(Boolean).map((value) => el('bdi', { textContent: value })))],
      [t('status'), (lead) => t(lead.status)], [t('assigned_employee'), (lead) => lead.assigned_employee], [t('lastContact'), (lead) => when(lead.last_contacted_at)], [t('next_follow_up_at'), (lead) => when(lead.next_follow_up_at)],
      ['', (lead) => {
        const buttons = lead.next_statuses.map((status) => el('button', { textContent: t(lead.status === 'disqualified' ? 'reactivate' : status), onclick: () => act(buttons, `${t('askStatus')}\n\n${lead.full_name} · ${t(lead.status)} ${lang === 'ar' ? '←' : '→'} ${t(status)}`, t(status), `/leads/${lead.id}/status`, t('saved'), reload, { status }) }));
        buttons.unshift(el('button', { textContent: t('edit'), onclick: () => formDialog({ title: `${t('editLead')} · #${lead.id}`, hint: t('editHint'), fields: leadFields(lead),
          submit: async (values) => { await api(`/leads/${lead.id}/edit`, { method: 'POST', body: trimmed(values) }); done(reload); } }) }));
        if (lead.can_assign) buttons.push(el('button', { textContent: t('assign'), onclick: () => openAssign(lead, reload) }));
        if (lead.can_follow_up || lead.next_follow_up_at) buttons.push(el('button', { textContent: t('followUp'), onclick: () => openFollowUp(lead, reload) }));
        if (lead.can_schedule) buttons.push(el('button', { textContent: t('book'), onclick: () => openBooking(lead, reload) }));
        if (lead.can_convert) buttons.push(el('button', { textContent: t('deal'), onclick: () => openDeal(lead, reload) }));
        if (lead.can_email) buttons.push(el('button', { textContent: t('write'), onclick: () => openEmail(lead) }));
        return el('div', { className: 'row' }, ...buttons);
      }],
    ], items),
  });
}

const roleText = (role) => TEXT[lang][role + '_role'] ?? t(role);

const employeeTable = (items, reload) => table([
  [t('name'), (row) => row.name], [t('role'), (row) => roleText(row.role)], [t('office'), (row) => row.regional_office], [t('email'), (row) => row.account], [t('open_leads'), (row) => row.open_leads], [t('upcoming_appointments'), (row) => row.upcoming_appointments],
  [t('status'), (row) => t(row.is_active ? 'active' : 'inactive')],
  ['', (row) => {
    const button = el('button', { textContent: t(row.is_active ? 'leftWork' : 'backToWork') });
    const work = `${t('open_leads')}: ${row.open_leads} · ${t('upcoming_appointments')}: ${row.upcoming_appointments}`;
    button.onclick = () => act([button], row.is_active ? `${row.name}\n${work}\n\n${t('askLeft')}` : `${row.name}\n\n${t('askBack')}`, button.textContent, `/employees/${row.id}/active`, t('saved'), reload, { is_active: !row.is_active });
    return button;
  }],
], items);

function showUsers() {
  const done = (reload) => { notify(t('saved'), 'good'); reload(); };
  const passwordField = { name: 'password', label: t('newPassword'), type: 'password', required: true, minLength: 10, maxLength: 500, autocomplete: 'new-password', dir: 'ltr' };
  listView({
    filters: [['accounts', t('accounts')], ['employees', t('employees')]], initial: 'accounts',
    add: { label: t('addUser'), open: async (reload) => {
      let staff;
      try { staff = (await api('/employees')).items; } catch (error) { notify(error.message); return; }
      formDialog({
        title: t('addUser'),
        fields: [{ name: 'email', label: t('email'), type: 'email', required: true, maxLength: 255, dir: 'ltr' }, passwordField,
          { name: 'role', label: t('role'), options: ['sales_agent', 'sales_manager', 'admin', 'employee'].map((role) => [role, roleText(role)]), value: 'sales_agent' },
          { name: 'employee_id', label: t('employee'), options: [['', t('noEmployee')], ...staff.map(({ id, name }) => [String(id), name])] },
          { name: 'new_employee', label: t('newEmployee'), maxLength: 200 }],
        submit: async (values) => { await api('/users', { method: 'POST', body: { ...values, employee_id: values.employee_id ? Number(values.employee_id) : null, new_employee: values.new_employee.trim() || null } }); done(reload); },
      });
    } },
    load: (offset, list) => api(list === 'employees' ? '/employees/all' : '/users'),
    render: (items, reload) => 'open_leads' in items[0] ? employeeTable(items, reload) : table([
      [t('email'), (user) => user.email + (user.is_me ? ` (${t('me')})` : '')], [t('role'), (user) => roleText(user.role)], [t('employee'), (user) => user.employee], [t('status'), (user) => t(user.is_active ? 'active' : 'inactive')],
      ['', (user) => {
        if (user.is_me) return '';
        const buttons = [el('button', { textContent: t(user.is_active ? 'disable' : 'enable') }), el('button', { textContent: t('resetPassword') })];
        buttons[0].onclick = () => act(buttons, `${t(user.is_active ? 'askDisable' : 'askEnable')}\n\n${user.email}`, buttons[0].textContent, `/users/${user.id}/active`, t('saved'), reload, { is_active: !user.is_active });
        buttons[1].onclick = () => formDialog({ title: `${t('resetPassword')} · ${user.email}`, fields: [passwordField],
          submit: async (values) => { await api(`/users/${user.id}/password`, { method: 'POST', body: values }); done(reload); } });
        return el('div', { className: 'row' }, ...buttons);
      }],
    ], items),
  });
}

function changePassword() {
  const field = { type: 'password', required: true, maxLength: 500, dir: 'ltr' };
  formDialog({
    title: t('changePassword'),
    fields: [{ ...field, name: 'current_password', label: t('currentPassword'), autocomplete: 'current-password' }, { ...field, name: 'new_password', label: t('newPassword'), minLength: 10, autocomplete: 'new-password' }],
    submit: async (values) => {
      const { access_token: token } = await api('/auth/password', { method: 'POST', body: values });
      sessionStorage.setItem('crm-token', token);
      notify(t('saved'), 'good');
    },
  });
}

function showEmails() {
  const statuses = ['pending_approval', 'approved', 'sending', 'sent', 'failed', 'rejected'];
  listView({
    filters: [...statuses.map((value) => [value, statusText(value)]), ['', t('all')]],
    initial: 'pending_approval',
    load: (offset, status) => api(`/emails?limit=${PAGE}&offset=${offset}${status && '&status=' + status}`),
    render: (items, reload) => el('div', { className: 'stack' }, ...items.map((email) => {
      const card = el('article', { className: 'card' },
        el('div', { className: 'row' }, el('h2', { textContent: email.subject, dir: 'auto' }), el('span', { className: 'badge', textContent: statusText(email.status) }),
          email.automation_archived ? el('span', { className: 'badge', textContent: t('archived') }) : null),
        el('p', { className: 'muted' }, `${t('to')}: `, el('bdi', { textContent: `${email.lead_name} <${email.recipient_email}>` }), ` · #${email.id} · ${when(email.created_at)}`),
        el('div', { className: 'body', textContent: email.body, dir: 'auto' }));
      if (email.can_decide) {
        const approve = el('button', { className: 'primary', textContent: t('approve') });
        const reject = el('button', { textContent: t('reject') });
        const about = `\n\n${t('to')}: ${email.recipient_email}\n${email.subject}`;
        // Drafts written by the model can still contain blanks such as [Your Name].
        const blanks = `${email.subject}\n${email.body}`.match(/\[[^\]\n]{2,60}\]/g);
        if (blanks) card.append(el('p', { className: 'error', textContent: `${t('blanks')} ${[...new Set(blanks)].join(' ')}`, dir: 'auto' }));
        approve.onclick = () => act([approve, reject], t('approveAsk') + about + (blanks ? `\n\n${t('blanks')} ${[...new Set(blanks)].join(' ')}` : ''), t('approve'), `/emails/${email.id}/approve`, t('approved'), reload, { version: email.version });
        reject.onclick = () => act([approve, reject], t('rejectAsk') + about, t('reject'), `/emails/${email.id}/reject`, t('rejected'), reload);
        const edit = email.can_edit ? el('button', { textContent: t('edit') }) : null;
        if (edit) edit.onclick = () => emailForm({ title: `${t('edit')} · ${email.lead_name}`, path: `/emails/${email.id}/edit`, subject: email.subject, body: email.body, done: () => { notify(t('saved'), 'good'); reload(); } });
        card.append(el('div', { className: 'row' }, approve, ...(edit ? [edit] : []), reject));
      }
      if (email.can_rewrite) card.append(el('div', { className: 'row' }, el('button', { textContent: t('rewrite'), onclick: () => emailForm({ title: `${t('writeTitle')} · ${email.lead_name}`, path: '/emails', extra: { lead_id: email.lead_id }, subject: email.subject, body: email.body, done: () => notify(t('draftSaved'), 'good') }) })));
      return card;
    })),
  });
}

function showAppointments() {
  listView({
    filters: [...['scheduled', 'completed', 'cancelled', 'no_show'].map((value) => [value, t(value)]), ['', t('all')]],
    initial: 'scheduled',
    load: (offset, status) => api(`/appointments?limit=${PAGE}&offset=${offset}${status && '&include_archived=false&status=' + status}`).then(({ items }) => ({ items })),
    render: (items, reload) => table([
      ['#', (row) => row.id], [t('lead'), (row) => row.lead_name ?? '#' + row.lead_id], [t('employee'), (row) => row.employee_name ?? '#' + row.employee_id],
      [t('start'), (row) => when(row.scheduled_start)], [t('end'), (row) => when(row.scheduled_end)],
      [t('status'), (row) => t(row.status) + (row.automation_archived ? ` (${t('archived')})` : '')], [t('notes'), (row) => row.notes],
      ['', (row) => {
        // Same rule as the server: only an ended, unarchived, scheduled appointment can be closed.
        if (row.status !== 'scheduled' || row.automation_archived) return '';
        if (new Date(row.scheduled_end) > new Date()) {
          if (!row.can_change) return row.calendar_sync_status === 'synced' ? '' : el('span', { className: 'muted', textContent: t(row.calendar_sync_status === 'failed' ? 'syncFailed' : 'syncing') });
          const move = el('button', { textContent: t('reschedule') });
          const drop = el('button', { textContent: t('cancelAppointment') });
          move.onclick = () => appointmentForm({ title: `${t('reschedule')} · ${row.lead_name ?? '#' + row.id}`, path: `/appointments/${row.id}/reschedule`, start: new Date(row.scheduled_start), minutes: Math.round((new Date(row.scheduled_end) - new Date(row.scheduled_start)) / 6e4), notes: row.notes ?? '', reload });
          drop.onclick = () => act([move, drop], `${t('cancelAsk')}\n\n${row.lead_name ?? ''} #${row.id} · ${when(row.scheduled_start)}`, t('cancelAppointment'), `/appointments/${row.id}/cancel`, t('saved'), reload);
          return el('div', { className: 'row' }, move, drop);
        }
        const done = el('button', { textContent: t('complete') });
        const missed = el('button', { textContent: t('noShow') });
        const about = `\n\n#${row.id} · ${when(row.scheduled_start)}`;
        done.onclick = () => act([done, missed], t('completeAsk') + about, t('complete'), `/appointments/${row.id}/complete`, t('saved'), reload);
        missed.onclick = () => act([done, missed], t('noShowAsk') + about, t('noShow'), `/appointments/${row.id}/no-show`, t('saved'), reload);
        return el('div', { className: 'row' }, done, missed);
      }],
    ], items),
  });
}

function showOpportunities() {
  const fields = ['external_id', 'account', 'product', 'sales_agent', 'deal_stage', 'close_date', 'close_value'];
  const closeWon = (deal, reload) => formDialog({
    title: `${t('wonTitle')} · ${deal.external_id}`,
    fields: [{ name: 'close_value', label: t('close_value'), type: 'number', min: '0.01', step: '0.01', required: true, dir: 'ltr' }],
    submit: async (values) => { await api(`/opportunities/${encodeURIComponent(deal.external_id)}/stage`, { method: 'POST', body: { deal_stage: 'Won', close_value: Number(values.close_value) } }); notify(t('saved'), 'good'); reload(); },
  });
  listView({
    search: 'searchDeals',
    add: me.role === 'admin' ? { label: t('addProduct'), open: () => formDialog({
      title: t('addProduct'),
      fields: [{ name: 'name', label: t('product'), required: true, maxLength: 200 }, { name: 'sales_price', label: t('price'), type: 'number', min: '0.01', step: '0.01', required: true, dir: 'ltr' }],
      submit: async (values) => { await api('/opportunities/products', { method: 'POST', body: values }); notify(t('saved'), 'good'); },
    }) } : undefined,
    filters: [['', t('all')], ...['Prospecting', 'Engaging', 'Won', 'Lost'].map((value) => [value, t(value)])],
    initial: '',
    load: (offset, stage, words) => api(`/opportunities?limit=${PAGE}&offset=${offset}${stage && '&deal_stage=' + stage}${words && '&search=' + encodeURIComponent(words)}`),
    render: (items, reload) => table([...fields.map((field) => [t(field), (row) => field === 'deal_stage' ? t(row[field]) : row[field]]),
      ['', (deal) => {
        const closed = deal.deal_stage === 'Won' || deal.deal_stage === 'Lost';
        const buttons = deal.next_stages.map((stage) => {
          const label = closed ? t('reopen') : t(stage);
          const question = `${t(closed ? 'askReopen' : 'askStage')}\n\n${deal.external_id} · ${deal.account ?? deal.product} · ${t(deal.deal_stage)} ${lang === 'ar' ? '←' : '→'} ${t(stage)}`;
          return el('button', { textContent: label, onclick: () => stage === 'Won' ? closeWon(deal, reload) : act(buttons, question, label, `/opportunities/${encodeURIComponent(deal.external_id)}/stage`, t('saved'), reload, { deal_stage: stage }) });
        });
        return el('div', { className: 'row' }, ...buttons);
      }]], items),
  });
}

/** Rows behind an assistant answer, so numbers can be checked against the data. */
function resultTable(result) {
  const data = result?.ok ? result.data : null;
  const rows = Array.isArray(data) ? data : data?.items ?? data?.rows;
  if (!Array.isArray(rows) || !rows.length || typeof rows[0] !== 'object') return null;
  const cell = (value) => {
    if (typeof value === 'string' && /^\d{4}-\d\d-\d\dT\d\d:\d\d/.test(value)) return when(value);
    return value !== null && typeof value === 'object' ? JSON.stringify(value) : value;
  };
  return table(Object.keys(rows[0]).map((key) => [t(key), (row) => cell(row[key])]), rows);
}

const YES = /^(yes|yep|ok|okay|sure|do it|confirm|نعم|[أا]يو[هة]|[أا]ه|تمام|ماشي|موافق|[أا]كيد|نف[ّ]?ذ)[.! ]*$/i;
const NO = /^(no|nope|cancel that|لا|ل[أا]|بلاش)[.! ]*$/i;

/** The conversation lives only in this tab and goes away on sign-out. Result tables are not kept. */
function savedChat() {
  try {
    const saved = JSON.parse(sessionStorage.getItem('crm-chat'));
    return Array.isArray(saved) ? saved.filter((message) => typeof message?.text === 'string') : [];
  } catch { return []; }
}

function saveChat() {
  try { sessionStorage.setItem('crm-chat', JSON.stringify(chat.filter((message) => !message.pending).slice(-40).map(({ result, ...message }) => message))); } catch { /* Full storage only costs the history after a reload. */ }
}

/** The last exchanges, as the server needs them to understand "cancel it". */
function recentTurns() {
  return chat.filter((message) => message.asked && !message.pending && !message.bad).slice(-6)
    .map((message) => ({ user: message.asked.slice(0, 2000), assistant: message.text.slice(0, 4000), references: (message.references ?? '').slice(0, 3000) }));
}

/** The model writes **bold**; show it as bold without ever parsing HTML. */
const formatted = (text) => text.split(/\*\*(.+?)\*\*/).map((part, i) => i % 2 ? el('strong', { textContent: part }) : part);

function drawChat() {
  if (current !== 'assistant' || !$('chat')) return;
  document.querySelector('#view form button').disabled = chat.some((message) => message.pending);
  $('chat').replaceChildren(...chat.map((message) => el('div', { className: 'card message' + (message.mine ? ' mine' : '') + (message.bad ? ' error' : ''), dir: 'auto' },
    ...(message.pending ? [t('thinking')] : message.mine ? [message.text] : formatted(message.text)), message.understood ? el('p', { className: 'muted', textContent: `${t('understood')} ${message.understood}` }) : null,
    message.confirm ? el('div', { className: 'row' }, el('button', { type: 'button', className: 'primary', textContent: t('doIt'), onclick: () => ask(t('doIt')) }), el('button', { type: 'button', textContent: t('dont'), onclick: () => ask(t('dont')) })) : null,
    message.result ? resultTable(message.result) : null)));
  $('chat').lastElementChild?.scrollIntoView({ block: 'nearest' });
}

async function ask(text) {
  if (chat.some((message) => message.pending)) return;
  const mine = chat;
  // A proposal can be answered only by the very next message.
  const proposal = mine.find((message) => message.confirm);
  const confirm = proposal?.confirm;
  if (proposal) proposal.confirm = null;
  const accepted = Boolean(confirm) && (text === t('doIt') || YES.test(text));
  if (confirm && !accepted && (text === t('dont') || NO.test(text))) {
    mine.push({ mine: true, text }, { asked: text, text: t('leftAsIs') });
    saveChat();
    drawChat();
    return;
  }
  const body = accepted ? { message: proposal.request, confirm } : { message: text, history: recentTurns() };
  const reply = { pending: true, text: '', asked: body.message.split('\n')[0] };
  mine.push({ mine: true, text }, reply);
  saveChat();
  drawChat();
  try {
    const answer = await api('/assistant', { method: 'POST', body });
    const understood = (answer.resolved_message ?? '').split('\n')[0];
    Object.assign(reply, { text: answer.answer, result: answer.tool_result, bad: Boolean(answer.error), references: answer.references, confirm: answer.confirmation,
      request: (answer.resolved_message ?? text).slice(0, 2000), understood: understood && understood !== text ? understood : '' });
  } catch (error) { Object.assign(reply, { text: `${t('modelFailed')} ${error.message}`, bad: true }); }
  reply.pending = false;
  if (mine !== chat) return;
  saveChat();
  drawChat();
}

function showAssistant() {
  const input = el('input', { maxLength: 2000, required: true, placeholder: t('ask'), ariaLabel: t('ask'), dir: 'auto', autocomplete: 'off' });
  const send = el('button', { className: 'primary', textContent: t('send') });
  const fresh = el('button', { type: 'button', textContent: t('newChat'), onclick: () => { chat = []; saveChat(); drawChat(); input.focus(); } });
  const form = el('form', { className: 'row' }, el('div', { className: 'grow' }, input), send, fresh);
  form.onsubmit = async (event) => {
    event.preventDefault();
    const text = input.value.trim();
    if (!text || chat.some((message) => message.pending)) return;
    input.value = '';
    await ask(text);
  };
  const examples = t('examples').map((example) => el('button', { type: 'button', textContent: example, onclick: () => { input.value = example; input.focus(); } }));
  $('view').replaceChildren(el('div', { className: 'row' }, ...examples), el('div', { id: 'chat', ariaLive: 'polite' }), form, el('p', { className: 'muted', textContent: t('memory') }));
  drawChat();
  input.focus();
}

const allowed = (view) => view in VIEWS && (view !== 'users' || me.role === 'admin') && (view !== 'home' || me.role !== 'employee');

function show(view, filter = '') {
  generation += 1;
  current = view;
  wanted = filter;
  notify('');
  $('tabs').replaceChildren(...Object.keys(VIEWS).filter(allowed).map((name) => {
    const button = el('button', { textContent: t(name), onclick: () => show(name) });
    if (name === view) button.setAttribute('aria-current', 'page');
    return button;
  }));
  VIEWS[view]();
}

function translate() {
  document.documentElement.lang = lang;
  document.documentElement.dir = lang === 'ar' ? 'rtl' : 'ltr';
  document.title = t('appName');
  document.querySelectorAll('[data-t]').forEach((node) => { node.textContent = t(node.dataset.t); });
  document.querySelectorAll('.lang').forEach((node) => { node.textContent = t('other'); });
}

function signOut(message = '') {
  generation += 1;
  sessionStorage.removeItem('crm-token');
  sessionStorage.removeItem('crm-chat');
  chat = [];
  if ($('confirm').open) $('confirm-no').click();
  document.querySelectorAll('dialog.form').forEach((dialog) => dialog.close());
  $('view').replaceChildren();
  $('app').hidden = true;
  $('login').hidden = false;
  $('login-error').textContent = message;
}

async function start() {
  if (!sessionStorage.getItem('crm-token')) return signOut();
  try {
    me = await api('/auth/me');
    if (!allowed(current)) current = Object.keys(VIEWS).find(allowed);
    $('who').textContent = me.email;
    $('login').hidden = true;
    $('app').hidden = false;
    show(current);
  } catch (error) { signOut(error.message); }
}

$('login-form').onsubmit = async (event) => {
  event.preventDefault();
  const form = event.target;
  const button = form.querySelector('button');
  button.disabled = true;
  $('login-error').textContent = '';
  try {
    const { access_token: token } = await api('/auth/login', { method: 'POST', body: { email: form.email.value.trim(), password: form.password.value } });
    sessionStorage.setItem('crm-token', token);
    form.reset();
    current = '';
    await start();
  } catch (error) { $('login-error').textContent = error.message; } finally { button.disabled = false; }
};
$('logout').onclick = () => signOut();
$('password').onclick = changePassword;
document.querySelectorAll('.lang').forEach((button) => { button.onclick = () => {
  lang = lang === 'ar' ? 'en' : 'ar';
  localStorage.setItem('crm-lang', lang);
  translate();
  if (!$('app').hidden) show(current);
}; });
translate();
start();
