import type { Me } from "./types";
import { useEffect, useState } from "react";
import { LOCALES } from "./i18n";
import { SchoolSetupPage } from "./pages/SchoolSetup";
import { ListsPage, ListPage } from "./pages/Lists";
import { ExamSeriesPage, ExternalExamsPage } from "./pages/ExternalExams";
import { Link, NavLink, Navigate, Route, Routes, useLocation } from "react-router";
import { useSession } from "./session";
import { Loading } from "./components/ui";
import { Emblem } from "./components/Emblem";
import { SignIn, SsoCallback } from "./pages/SignIn";
import { SearchPage } from "./pages/Search";
import { DocumentPage } from "./pages/Document";
import { FilesPage, FilePage } from "./pages/Files";
import { FilePlanPage } from "./pages/FilePlan";
import { CapturePage, BatchesPage, BatchPage } from "./pages/Capture";
import { DispositionsPage } from "./pages/Dispositions";
import { ArchivesPage, BillingPage, OcrQueuePage, TransferPage } from "./pages/RecordsMore";
import { OversightPage } from "./pages/Oversight";
import { ClassPage, ClassesPage, MyClassesPage } from "./pages/Classes";
import { AdmissionsPage } from "./pages/Admissions";
import { AttendanceOfficePage } from "./pages/AttendanceOffice";
import { EnquirePage } from "./pages/Enquire";
import { ApplyPage } from "./pages/Apply";
import { ImportPage, LearnerPage, LearnersPage } from "./pages/Learners";
import { LearnerRecordPage, MyRecordPage } from "./pages/LearnerRecord";
import { PhotosPage } from "./pages/Photos";
import { CalendarPage } from "./pages/Calendar";
import { MessagesPage, ModerationPage, useUnread } from "./pages/Messages";
import { MonitoringPage } from "./pages/Monitoring";
import { ArmyPage, ArmySchoolPage } from "./pages/Army";
import { ArmyPerformancePage } from "./pages/ArmyPerformance";
import {
  ArmyCoursesPage,
  ArmyPostingPage,
  ArmyPostingsPage,
  ArmySittingPage,
  ArmyWardPage,
  ArmyWardsPage,
  NacoePage,
} from "./pages/ArmyPeople";
import { InfrastructurePage, SitePage } from "./pages/Infrastructure";
import { RepairPage, RepairsPage } from "./pages/Repairs";
import { AccessPage } from "./pages/Access";
import { ReissuePage, ReissuesPage } from "./pages/Reissue";
import { InspectionPage, InspectionsPage } from "./pages/Inspections";
import { NotificationsPage, useNotificationCount } from "./pages/Notifications";
import { BroadcastsPage } from "./pages/Broadcasts";
import { AttendancePage, StaffAttendancePage } from "./pages/Attendance";
import { AbsenceRequestsPage, LessonsPage } from "./pages/Absence";
import { DevPayPage, FeesPage } from "./pages/Fees";
import { FinancePage } from "./pages/Finance";
import { CataloguePage } from "./pages/Catalogue";
import { CurriculumOversightPage, LessonPlansPage, SchemesPage } from "./pages/Curriculum";
import { ComplianceClassPage, CompliancePage, LearningProfilePage } from "./pages/Compliance";
import { DaybookPage } from "./pages/Daybook";
import { ReportConcernPage, SafeguardingCasePage, SafeguardingPage } from "./pages/Safeguarding";
import { BehaviourLearnerPage, BehaviourPage, InterventionPage, MyBehaviourPage, WellbeingPage } from "./pages/Behaviour";
import { AdjustmentsPage, MySendPage, SendApprovalPage, SendApprovalsPage, SendPage, SendProfilePage } from "./pages/Send";
import { ExamArrangementsPage, StatutoryPage, StatutoryQueuePage } from "./pages/SendStatutory";
import { EntranceExamPage, EntrancePage, ItemBankPage, MyEntrancePage } from "./pages/Entrance";
import { CbtKiosk } from "./pages/Cbt";
import { AwardListPage, CertificatePage, CertificatesPage, MyCertificatesPage, RequestsPage, SchoolCertificatesPage, VerifyPage } from "./pages/Certificates";
import { MyLearningPage, TransferRecordPage, family } from "./pages/Portal";
import { AssignmentPage, CoursePage, CoursesPage, GradebookPage, LecturePage } from "./pages/Learning";
import { RubricsPage } from "./pages/Rubrics";
import { ProvidersApp } from "./pages/Providers";
import { ProviderEntryPage, ProvidersRegisterPage, RegistrationPage, RegistrationsPage } from "./pages/Registrations";
import { ExamTimetablePage, MarkbookPage, PaperMarksPage, MyChildrenPage, ReportCardPage, ResultsPage, TranscriptPage } from "./pages/Results";

const RECORDS = ["/", "/documents", "/files", "/file-plan", "/capture", "/batches", "/dispositions", "/oversight", "/ocr", "/billing", "/archives"];

interface NavItem {
  to: string;
  label: string;
  show: boolean;
}

function Shell({ children }: { children: React.ReactNode }) {
  const s = useSession();
  const me = s.me!;
  const loc = useLocation();
  const unread = useUnread();
  const notices = useNotificationCount();
  // The page's language for screen readers and spell-checkers (WCAG 3.1.1).
  useEffect(() => {
    document.documentElement.lang = me.locale && me.locale !== "en" ? me.locale : "en-NG";
  }, [me.locale]);
  const { familyOnly: parentOnly, parent, student } = family(me.grants);
  const inRecords = !parentOnly && RECORDS.some((p) => (p === "/" ? loc.pathname === "/" : loc.pathname.startsWith(p)));
  const teacher = me.grants.some((g) => g.role === "TCH");
  const school: NavItem[] = [
    { to: "/daybook", label: "Daybook", show: s.can("daybook:use") },
    { to: "/safeguarding", label: "Safeguarding", show: s.can("safeguarding_case:manage", "safeguarding_case:view") },
    { to: "/report-concern", label: "Report a concern", show: s.can("safeguarding_concern:record") && !s.can("safeguarding_case:manage") },
    { to: "/behaviour", label: "Behaviour", show: s.can("behaviour:record") },
    { to: "/wellbeing", label: "Wellbeing", show: s.can("wellbeing:follow_up", "intervention:manage") },
    { to: "/send", label: "SEND", show: s.can("send:manage", "send_plan:approve") || (s.can("send_profile:view") && s.cell("send_profile:view") !== "A") },
    { to: "/adjustments", label: "Adjustments", show: s.can("send_adjustments:view") && !s.can("send:manage") },
    { to: "/send/statutory", label: "Statutory SEND", show: s.can("send_statutory:decide") },
    { to: "/attendance", label: "Attendance", show: s.can("attendance:mark", "attendance:amend", "monitoring:view") },
    { to: "/attendance-office", label: "Attendance office", show: s.can("attendance:amend", "monitoring:view") },
    { to: "/lessons", label: "Lesson register", show: teacher && s.can("attendance:mark") },
    { to: "/absence-requests", label: "Absence requests", show: s.can("attendance:mark", "attendance:amend") },
    { to: "/staff-attendance", label: "Staff attendance", show: s.can("staff_attendance:record") },
    { to: "/markbook", label: "Markbook", show: teacher || s.can("markbook:edit") },
    { to: "/results", label: "Results", show: s.can("results:approve") },
    { to: "/exam-timetable", label: "Exams", show: s.can("exam:schedule", "markbook:edit") },
    { to: "/external-exams", label: "External exams", show: s.can("exam_entry:manage") },
    { to: "/certificates", label: "Certificates", show: s.can("certificate:prepare", "certificate:issue", "certificate:revoke") },
    { to: "/entrance", label: "Entrance exams", show: s.can("entrance:manage", "entrance:register", "entrance:mark", "entrance:approve") },
    { to: "/lesson-plans", label: "Lesson plans", show: s.can("lesson_plan:write", "lesson_plan:approve") },
    { to: "/curriculum-oversight", label: "Curriculum oversight", show: s.can("curriculum:oversee") && !!s.institution },
    { to: "/schemes", label: "Schemes of work", show: s.can("scheme:manage", "curriculum:oversee") },
    { to: "/curriculum-catalogue", label: "Curriculum catalogue", show: s.can("scheme:manage", "curriculum:oversee", "class:manage") },
    { to: "/compliance", label: "Curriculum compliance", show: s.can("compliance:view") },
    { to: "/learners", label: "Learners", show: s.can("learner:register") || (s.can("learner:view") && s.cell("learner:view") !== "C") },
    { to: "/admissions", label: "Admissions", show: s.can("learner:register", "admission:decide") },
    { to: "/photos", label: "Photos", show: s.can("learner:register", "staff:edit", "staff:view") },
    { to: "/lists", label: "Lists", show: s.can("learner:view", "learner:register") },
    { to: "/school-setup", label: "School set-up", show: s.can("school_setup:manage", "integration:manage") },
    { to: "/classes", label: "Classes", show: s.can("class:manage", "teaching:assign", "learner:register") },
    { to: "/my-classes", label: "My classes", show: me.grants.some((g) => g.role === "TCH") },
    { to: "/courses", label: "Courses and lectures", show: teacher },
    { to: "/fees", label: "Fees", show: s.can("payment:record", "fee_rules:publish", "invoice:view_pay") && s.cell("invoice:view_pay") !== "A" },
    { to: "/finance", label: "Finance", show: s.can("expense:record", "expense:approve", "finance:reconcile") },
    { to: "/calendar", label: "Calendar", show: s.can("calendar:manage", "curriculum:publish", "class:manage") },
    { to: "/access", label: "Staff access", show: s.can("user:manage") },
  ];
  const records: NavItem[] = [
    { to: "/", label: "Search", show: true },
    { to: "/files", label: "Files", show: s.can("file:manage", "records:admin", "records:oversight") },
    { to: "/file-plan", label: "File plan", show: s.can("file:manage", "records:admin", "records:oversight") },
    { to: "/capture", label: "My scanning", show: s.can("document:capture") },
    { to: "/batches", label: "Batches", show: s.can("records:admin", "document:index", "records:oversight") },
    { to: "/ocr", label: "Reading scans", show: s.can("records:admin") },
    { to: "/billing", label: "Scanning billing", show: s.can("records:admin", "records:oversight") },
    { to: "/archives", label: "To the State Archives", show: s.can("records:admin", "archives:receive") },
    { to: "/dispositions", label: "Paper disposal", show: s.can("archives:receive", "records:oversight") },
    { to: "/oversight", label: "Overview", show: s.can("records:oversight", "records:admin") },
  ];
  const scopes = me.grants.filter((g, i, a) => a.findIndex((x) => x.scope_node_id === g.scope_node_id) === i);
  return (
    <>
      <a className="skip" href="#main">
        Skip to content
      </a>
      <header className="bar">
        <div className="bar-inner">
          <span className="brand">
            <Emblem code={me.tenant_code} size={34} />
            <span className="brand-name">
              Syntegra Education
              <span className="brand-line">Engage EdTech</span>
            </span>
          </span>
          <nav aria-label="Main">
            {parentOnly && student && <NavLink to="/my-record">{s.t("My record")}</NavLink>}
            {parentOnly && student && <NavLink to="/learning">{s.t("My learning")}</NavLink>}
            {parentOnly && <NavLink to="/courses">{s.t("Courses and lectures")}</NavLink>}
            {parentOnly && parent && <NavLink to="/children">{s.t("My children")}</NavLink>}
            {parentOnly && parent && <NavLink to="/fees">{s.t("Fees")}</NavLink>}
            {parentOnly && <NavLink to="/my-behaviour">{s.t(student ? "Behaviour and check-in" : "Behaviour")}</NavLink>}
            {parentOnly && <NavLink to="/my-send">{s.t(student ? "My support" : "Support")}</NavLink>}
            {parentOnly && parent && <NavLink to="/my-entrance">{s.t("Entrance exams")}</NavLink>}
            {parentOnly && parent && me.tenant_code === "NG-ARMY" && <NavLink to="/army/wards">{s.t("Army sponsor")}</NavLink>}
            {parentOnly && <NavLink to="/certificates/mine">{s.t("Certificates")}</NavLink>}
            <NavLink to="/messages">
              {s.t("Messages")}
              {unread > 0 && (
                <span className="nav-count" aria-label={`${unread} unread`}>
                  {unread > 99 ? "99+" : unread}
                </span>
              )}
            </NavLink>
            {s.can("monitoring:view") && me.tenant_code === "NG-ARMY" && <NavLink to="/army" end>{s.t("Army education")}</NavLink>}
            {s.can("monitoring:view") && me.tenant_code === "NG-ARMY" && <NavLink to="/army/performance">{s.t("Army dashboard")}</NavLink>}
            {!parentOnly && s.can("army_ward:view") && me.tenant_code === "NG-ARMY" && <NavLink to="/army/wards">{s.t("Wards of personnel")}</NavLink>}
            {!parentOnly && s.can("army_posting:manage") && me.tenant_code === "NG-ARMY" && <NavLink to="/army/postings">{s.t("Postings")}</NavLink>}
            {!parentOnly && s.can("naec_course:view") && me.tenant_code === "NG-ARMY" && <NavLink to="/army/courses">{s.t("NAEC courses")}</NavLink>}
            {!parentOnly && s.can("nacoe:manage") && me.tenant_code === "NG-ARMY" &&
              (s.institution?.level_codes.includes("nce") || s.can("naec_course:view")) && <NavLink to="/army/nacoe">{s.t("NACOE")}</NavLink>}
            {s.can("monitoring:view") && <NavLink to="/monitoring">{s.t("Monitoring")}</NavLink>}
            {!parentOnly && s.cell("institution:edit") === "Y" && <NavLink to="/registrations">{s.t("Private schools")}</NavLink>}
            {!parentOnly && s.can("infrastructure:view") && <NavLink to="/infrastructure" end>{s.t("Infrastructure")}</NavLink>}
            {!parentOnly && s.can("infrastructure:view") && <NavLink to="/infrastructure/repairs">{s.t("Repairs")}</NavLink>}
            {!parentOnly && s.can("inspection:view", "inspection:configure") && <NavLink to="/inspections">{s.t("Inspections")}</NavLink>}
            {s.can("message:moderate") && <NavLink to="/moderation">{s.t("Reports")}</NavLink>}
            {!parentOnly &&
              school.filter((n) => n.show).map((n) => (
                <NavLink key={n.to} to={n.to}>
                  {s.t(n.label)}
                </NavLink>
              ))}
            {!parentOnly && (
              <Link to="/" className={inRecords ? "active" : ""} aria-current={inRecords ? "page" : undefined}>
                {s.t("Records")}
              </Link>
            )}
          </nav>
          <div className="who">
            <label className="sr" htmlFor="scope">
              {s.t("Working at")}
            </label>
            <div className="who-row">
              <select id="scope" value={me.active_scope_id} onChange={(e) => void s.switchScope(e.target.value)}>
                {scopes.map((g) => (
                  <option key={g.scope_node_id} value={g.scope_node_id}>
                    {g.scope_name ?? "Scope"} · {g.role_name ?? g.role}
                  </option>
                ))}
              </select>
              <NavLink to="/notifications" className="bell" aria-label={notices > 0 ? `${s.t("Notifications")}, ${notices} unread` : s.t("Notifications")}>
                <span aria-hidden="true">🔔</span>
                {notices > 0 && (
                  <span className="nav-count" aria-hidden="true">
                    {notices > 99 ? "99+" : notices}
                  </span>
                )}
              </NavLink>
            </div>
            <div className="who-row">
              <IdentityMenu me={me} />
              <LanguagePicker />
              <button className="link" onClick={() => void s.signOut()}>
                {s.t("Sign out")}
              </button>
            </div>
          </div>
        </div>
      </header>
      {inRecords && (
        <nav className="subnav" aria-label="Records">
          <div className="subnav-inner">
            {records.filter((n) => n.show).map((n) => (
              <NavLink key={n.to} to={n.to} end={n.to === "/"}>
                {s.t(n.label)}
              </NavLink>
            ))}
          </div>
        </nav>
      )}
      {!parentOnly && <InstitutionBar />}
      <main id="main" className="main">
        {children}
      </main>
    </>
  );
}

function LanguagePicker() {
  const s = useSession();
  const [busy, setBusy] = useState(false);
  return (
    <>
      <label className="sr" htmlFor="language">
        {s.t("Language")}
      </label>
      <select
        id="language"
        className="lang"
        value={s.me?.locale ?? "en"}
        disabled={busy}
        onChange={(e) => {
          setBusy(true);
          void s.setLocale(e.target.value).finally(() => setBusy(false));
        }}
      >
        {LOCALES.map((l) => (
          <option key={l.code} value={l.code} lang={l.code}>
            {l.name}
          </option>
        ))}
      </select>
    </>
  );
}

function InstitutionBar() {
  const s = useSession();
  if (s.institutions.length <= 1) {
    return s.institution ? (
      <div className="inst-bar">
        <Emblem code={s.me?.tenant_code} size={48} />
        <span className="eyebrow">{s.t("Institution")}</span> <strong>{s.institution.name}</strong>{" "}
        <span className="muted mono">{s.institution.institution_code}</span>
      </div>
    ) : null;
  }
  return (
    <div className="inst-bar">
      <Emblem code={s.me?.tenant_code} size={48} />
      <label className="eyebrow" htmlFor="inst">
        {s.t("Institution")}
      </label>
      <select id="inst" value={s.institution?.id ?? ""} onChange={(e) => s.chooseInstitution(e.target.value)}>
        <option value="">{s.t("All institutions in scope (search only)")}</option>
        {s.institutions.map((i) => (
          <option key={i.id} value={i.id}>
            {i.name} · {i.lga}
          </option>
        ))}
      </select>
    </div>
  );
}

export function App() {
  const s = useSession();
  const loc = useLocation();
  if (loc.pathname.startsWith("/sso/callback")) return <SsoCallback />;
  if (loc.pathname === "/cbt") return <CbtKiosk />;
  if (loc.pathname === "/verify") return <VerifyPage />;
  if (loc.pathname === "/certificates/reissue") return <ReissuePage />;
  if (loc.pathname === "/enquire") return <EnquirePage />;
  if (loc.pathname === "/apply") return <ApplyPage />;
  if (loc.pathname === "/providers" || loc.pathname.startsWith("/providers/"))
    return (
      <Routes>
        <Route path="/providers/*" element={<ProvidersApp />} />
      </Routes>
    );
  if (s.status === "loading") return <Loading what="Signing you in" />;
  if (s.status === "signedout") return <SignIn />;
  const home = s.me ? family(s.me.grants) : null;
  const landing = !home?.familyOnly ? null : home.parent ? "/children" : "/learning";
  return (
    <Shell>
      <Routes>
        <Route path="/" element={landing ? <Navigate to={landing} replace /> : <SearchPage />} />
        <Route path="/messages" element={<MessagesPage />} />
        <Route path="/messages/:id" element={<MessagesPage />} />
        <Route path="/moderation" element={<ModerationPage />} />
        <Route path="/notifications" element={<NotificationsPage />} />
        <Route path="/broadcasts" element={<BroadcastsPage />} />
        <Route path="/monitoring" element={<MonitoringPage />} />
        <Route path="/registrations" element={<RegistrationsPage />} />
        <Route path="/registrations/providers" element={<ProvidersRegisterPage />} />
        <Route path="/registrations/providers/:id" element={<ProviderEntryPage />} />
        <Route path="/registrations/:ref" element={<RegistrationPage />} />
        <Route path="/army" element={<ArmyPage />} />
        <Route path="/army/performance" element={<ArmyPerformancePage />} />
        <Route path="/army/schools/:id" element={<ArmySchoolPage />} />
        <Route path="/army/wards" element={<ArmyWardsPage />} />
        <Route path="/army/wards/:id" element={<ArmyWardPage />} />
        <Route path="/army/postings" element={<ArmyPostingsPage />} />
        <Route path="/army/postings/:id" element={<ArmyPostingPage />} />
        <Route path="/army/courses" element={<ArmyCoursesPage />} />
        <Route path="/army/courses/sittings/:id" element={<ArmySittingPage />} />
        <Route path="/army/nacoe" element={<NacoePage />} />
        <Route path="/infrastructure" element={<InfrastructurePage />} />
        <Route path="/infrastructure/repairs" element={<RepairsPage />} />
        <Route path="/access" element={<AccessPage />} />
        <Route path="/certificates/reissues" element={<ReissuesPage />} />
        <Route path="/infrastructure/repairs/:id" element={<RepairPage />} />
        <Route path="/infrastructure/:id" element={<SitePage />} />
        <Route path="/inspections" element={<InspectionsPage />} />
        <Route path="/inspections/:id" element={<InspectionPage />} />
        <Route path="/attendance" element={<AttendancePage />} />
        <Route path="/attendance-office" element={<AttendanceOfficePage />} />
        <Route path="/staff-attendance" element={<StaffAttendancePage />} />
        <Route path="/lessons" element={<LessonsPage />} />
        <Route path="/absence-requests" element={<AbsenceRequestsPage />} />
        <Route path="/markbook" element={<MarkbookPage />} />
        <Route path="/results" element={<ResultsPage />} />
        <Route path="/exam-timetable" element={<ExamTimetablePage />} />
        <Route path="/exam-papers/:id/marks" element={<PaperMarksPage />} />
        <Route path="/school-setup" element={<SchoolSetupPage />} />
        <Route path="/lists" element={<ListsPage />} />
        <Route path="/lists/:id" element={<ListPage />} />
        <Route path="/external-exams" element={<ExternalExamsPage />} />
        <Route path="/external-exams/:id" element={<ExamSeriesPage />} />
        <Route path="/entrance" element={<EntrancePage />} />
        <Route path="/entrance/items" element={<ItemBankPage />} />
        <Route path="/entrance/:id" element={<EntranceExamPage />} />
        <Route path="/my-entrance" element={<MyEntrancePage />} />
        <Route path="/certificates" element={<CertificatesPage />} />
        <Route path="/certificates/mine" element={<MyCertificatesPage />} />
        <Route path="/certificates/requests" element={<RequestsPage />} />
        <Route path="/certificates/lists/:id" element={<AwardListPage />} />
        <Route path="/certificates/school/:id" element={<SchoolCertificatesPage />} />
        <Route path="/certificates/:id" element={<CertificatePage />} />
        <Route path="/lesson-plans" element={<LessonPlansPage />} />
        <Route path="/daybook" element={<DaybookPage />} />
        <Route path="/safeguarding" element={<SafeguardingPage />} />
        <Route path="/safeguarding/cases/:id" element={<SafeguardingCasePage />} />
        <Route path="/report-concern" element={<ReportConcernPage />} />
        <Route path="/behaviour" element={<BehaviourPage />} />
        <Route path="/behaviour/learners/:id" element={<BehaviourLearnerPage />} />
        <Route path="/wellbeing" element={<WellbeingPage />} />
        <Route path="/interventions/:id" element={<InterventionPage />} />
        <Route path="/my-behaviour" element={<MyBehaviourPage />} />
        <Route path="/send" element={<SendPage />} />
        <Route path="/send/profiles/:id" element={<SendProfilePage />} />
        <Route path="/send/approvals" element={<SendApprovalsPage />} />
        <Route path="/send/approvals/:planId" element={<SendApprovalPage />} />
        <Route path="/send/statutory" element={<StatutoryQueuePage />} />
        <Route path="/send/statutory/:id" element={<StatutoryPage />} />
        <Route path="/send/exam-arrangements" element={<ExamArrangementsPage />} />
        <Route path="/adjustments" element={<AdjustmentsPage />} />
        <Route path="/my-send" element={<MySendPage />} />
        <Route path="/curriculum-oversight" element={<CurriculumOversightPage />} />
        <Route path="/curriculum-catalogue" element={<CataloguePage />} />
        <Route path="/schemes" element={<SchemesPage />} />
        <Route path="/compliance" element={<CompliancePage />} />
        <Route path="/compliance/classes/:id" element={<ComplianceClassPage />} />
        <Route path="/learners/:id/learning-profile" element={<LearningProfilePage />} />
        <Route path="/report-cards/:id" element={<ReportCardPage />} />
        <Route path="/transcripts/:id" element={<TranscriptPage />} />
        <Route path="/children" element={<MyChildrenPage />} />
        <Route path="/learning" element={<MyLearningPage />} />
        <Route path="/courses" element={<CoursesPage />} />
        <Route path="/courses/:id" element={<CoursePage />} />
        <Route path="/courses/:id/gradebook" element={<GradebookPage />} />
        <Route path="/lectures/:id" element={<LecturePage />} />
        <Route path="/assignments/:id" element={<AssignmentPage />} />
        <Route path="/rubrics/:institutionId" element={<RubricsPage />} />
        <Route path="/transfer-records/:id" element={<TransferRecordPage />} />
        <Route path="/fees" element={<FeesPage />} />
        <Route path="/finance" element={<FinancePage />} />
        <Route path="/pay/dev/:ref" element={<DevPayPage />} />
        <Route path="/documents/:id" element={<DocumentPage />} />
        <Route path="/files" element={<FilesPage />} />
        <Route path="/files/:id" element={<FilePage />} />
        <Route path="/file-plan" element={<FilePlanPage />} />
        <Route path="/capture" element={<CapturePage />} />
        <Route path="/batches" element={<BatchesPage />} />
        <Route path="/batches/:id" element={<BatchPage />} />
        <Route path="/dispositions" element={<DispositionsPage />} />
        <Route path="/ocr" element={<OcrQueuePage />} />
        <Route path="/billing" element={<BillingPage />} />
        <Route path="/archives" element={<ArchivesPage />} />
        <Route path="/archives/:id" element={<TransferPage />} />
        <Route path="/oversight" element={<OversightPage />} />
        <Route path="/learners" element={<LearnersPage />} />
        <Route path="/photos" element={<PhotosPage />} />
        <Route path="/learners/:id" element={<LearnerPage />} />
        <Route path="/learners/:id/record" element={<LearnerRecordPage />} />
        <Route path="/my-record" element={<MyRecordPage />} />
        <Route path="/class-lists" element={<ImportPage />} />
        <Route path="/admissions" element={<AdmissionsPage />} />
        <Route path="/classes" element={<ClassesPage />} />
        <Route path="/classes/:id" element={<ClassPage />} />
        <Route path="/my-classes" element={<MyClassesPage />} />
        <Route path="/calendar" element={<CalendarPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </Shell>
  );
}

/** Pages that work on one institution say so when none is chosen. */
export function NeedInstitution() {
  return (
    <div className="empty">
      <strong>Choose an institution</strong>
      <div>Pick one from the list above to see its files, file plan and batches.</div>
    </div>
  );
}

const METHOD: Record<string, string> = {
  dev: "development sign-in",
  oidc: "work account",
  email_code: "email code",
  sms_code: "SMS code",
};

/** Who is signed in, in the header's top-right corner: the name and user name. Opening it shows
 * where they are working (a school's name, code and address) and the sign-in before this one, so
 * nobody works under someone else's account unnoticed and a sign-in that was not theirs stands out. */
export function IdentityMenu({ me }: { me: Me }) {
  const prev = me.previous_sign_in_at ? new Date(me.previous_sign_in_at) : null;
  const name = me.display_name ?? me.login ?? "Signed in";
  return (
    <details className="me-menu">
      <summary className="me" aria-label={`Signed in as ${name}${me.login && me.login !== name ? ` (${me.login})` : ""}`}>
        {name}
        {me.login && me.login !== name && <span className="me-login"> ({me.login})</span>}
      </summary>
      <div className="me-panel" role="region" aria-label="Signed in as">
        <dl>
          <dt>Signed in as</dt>
          <dd>
            {name}
            {me.login && me.login !== name && <> · {me.login}</>}
            {me.tenant_code && <> · {me.tenant_code}</>}
          </dd>
          {me.place_name && (
            <>
              <dt>Working at</dt>
              <dd>
                {me.place_name}
                {me.place_code && <> ({me.place_code})</>}
                {me.place_address && <div className="me-address">{me.place_address}</div>}
              </dd>
            </>
          )}
          <dt>Previous sign-in</dt>
          <dd>
            {prev ? (
              <>
                {prev.toLocaleString()}
                {me.previous_sign_in_ip && <> from {me.previous_sign_in_ip}</>}
                {me.previous_sign_in_method && <> ({METHOD[me.previous_sign_in_method] ?? me.previous_sign_in_method})</>}
              </>
            ) : (
              "None: this is the first sign-in to this account"
            )}
          </dd>
        </dl>
        <p className="me-warn">Not you? Sign out and tell your administrator.</p>
      </div>
    </details>
  );
}
