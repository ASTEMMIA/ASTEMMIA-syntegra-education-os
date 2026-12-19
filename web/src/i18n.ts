/**
 * Interface languages (ADR-068, SMIS-PLT-007): English (Nigeria), Hausa, Yorùbá, Igbo and French.
 *
 * Keyed by the English text, so a string without a translation shows in English. The packs cover
 * the navigation and the page frame; screens move into them a page at a time. Every translation
 * here is a first draft, to be checked by native-speaker teachers before release.
 */

export type Locale = "en" | "ha" | "yo" | "ig" | "fr";

export const LOCALES: { code: Locale; name: string }[] = [
  { code: "en", name: "English" },
  { code: "ha", name: "Hausa" },
  { code: "yo", name: "Yorùbá" },
  { code: "ig", name: "Igbo" },
  { code: "fr", name: "Français" },
];

type Pack = Record<string, string>;

// [French, Hausa, Yorùbá, Igbo]
const T: Record<string, [string, string, string, string]> = {
  Messages: ["Messages", "Saƙonni", "Àwọn ìfiránṣẹ́", "Ozi"],
  Records: ["Dossiers", "Bayanan ajiya", "Àwọn àkọsílẹ̀", "Ndekọ"],
  "Sign out": ["Se déconnecter", "Fita", "Jáde", "Pụọ"],
  Notifications: ["Notifications", "Sanarwa", "Àwọn ìkéde", "Ọkwa"],
  Language: ["Langue", "Harshe", "Èdè", "Asụsụ"],
  "Working at": ["Lieu de travail", "Wurin aiki", "Ibi iṣẹ́", "Ebe ọrụ"],
  Institution: ["Établissement", "Cibiya", "Ilé-ẹ̀kọ́", "Ụlọ ọrụ"],
  Daybook: ["Agenda", "Littafin ayyuka", "Ìwé iṣẹ́ ojoojúmọ́", "Akwụkwọ ọrụ ụbọchị"],
  Safeguarding: ["Protection de l'enfance", "Kare yara", "Ààbò ọmọdé", "Nchekwa ụmụaka"],
  "Report a concern": ["Signaler une inquiétude", "Kai rahoton damuwa", "Ròyìn ìdààmú", "Kọọ nsogbu"],
  Behaviour: ["Comportement", "Halayya", "Ìwà", "Omume"],
  Wellbeing: ["Bien-être", "Jin daɗi", "Àlàáfíà", "Ọdịmma"],
  SEND: ["Besoins particuliers", "Bukatu na musamman", "Àìní pàtàkì", "Mkpa pụrụ iche"],
  "Statutory SEND": ["Besoins particuliers (statutaire)", "Bukatu na musamman (doka)", "Àìní pàtàkì (òfin)", "Mkpa pụrụ iche (iwu)"],
  Adjustments: ["Aménagements", "Sauye-sauye", "Àtúnṣe", "Mgbanwe"],
  Attendance: ["Présence", "Halarta", "Wíwá sí ilé-ìwé", "Ọbịbịa"],
  "Attendance office": ["Bureau des présences", "Ofishin halarta", "Ọ́fíìsì wíwá", "Ọfịs ọbịbịa"],
  "Lesson register": ["Registre des cours", "Rajistar darasi", "Ìwé orúkọ ẹ̀kọ́", "Ndekọ nkuzi"],
  "Absence requests": ["Demandes d'absence", "Neman izinin rashin zuwa", "Ìbéèrè àìwá", "Arịrịọ maka anọghị"],
  "Staff attendance": ["Présence du personnel", "Halartar ma'aikata", "Wíwá òṣìṣẹ́", "Ọbịbịa ndị ọrụ"],
  Markbook: ["Carnet de notes", "Littafin maki", "Ìwé máàkì", "Akwụkwọ akara"],
  Results: ["Résultats", "Sakamako", "Èsì", "Nsonaazụ"],
  Exams: ["Examens", "Jarrabawa", "Ìdánwò", "Ule"],
  "External exams": ["Examens externes", "Jarrabawar waje", "Ìdánwò ìta", "Ule mpụga"],
  "Entrance exams": ["Examens d'entrée", "Jarrabawar shiga", "Ìdánwò àbáwọlé", "Ule mbata"],
  Learners: ["Élèves", "Ɗalibai", "Akẹ́kọ̀ọ́", "Ụmụ akwụkwọ"],
  Classes: ["Classes", "Azuzuwa", "Kíláàsì", "Klaasị"],
  "My classes": ["Mes classes", "Azuzuwana", "Kíláàsì mi", "Klaasị m"],
  "Lesson plans": ["Plans de cours", "Tsare-tsaren darasi", "Ètò ẹ̀kọ́", "Atụmatụ nkuzi"],
  "Schemes of work": ["Progressions", "Tsarin aiki", "Ètò iṣẹ́", "Usoro ọrụ"],
  "Courses and lectures": ["Cours et conférences", "Kwasa-kwasai da laccoci", "Kọ́ọ̀sì àti ìkówèé", "Ọmụmụ na nkuzi"],
  Admissions: ["Admissions", "Shigar da ɗalibai", "Gbígbà wọlé", "Nnabata"],
  Photos: ["Photos", "Hotuna", "Àwọn fọ́tò", "Foto"],
  Fees: ["Frais scolaires", "Kuɗin makaranta", "Owó ilé-ìwé", "Ụgwọ akwụkwọ"],
  Finance: ["Finances", "Kuɗi", "Ìṣúná", "Ego"],
  Certificates: ["Certificats", "Takardun shaida", "Ìwé-ẹ̀rí", "Asambodo"],
  Calendar: ["Calendrier", "Kalanda", "Kàlẹ́ńdà", "Kalenda"],
  "Curriculum catalogue": ["Catalogue des programmes", "Kundin manhaja", "Àkójọ ètò ẹ̀kọ́", "Ndepụta usoro ọmụmụ"],
  "Curriculum compliance": ["Conformité au programme", "Bin manhaja", "Ìtẹ̀lé ètò ẹ̀kọ́", "Irube isi n'usoro ọmụmụ"],
  "Curriculum oversight": ["Suivi des programmes", "Sa ido kan manhaja", "Àbójútó ètò ẹ̀kọ́", "Nlekọta usoro ọmụmụ"],
  "Staff access": ["Accès du personnel", "Damar ma'aikata", "Àǹfààní òṣìṣẹ́", "Ohere ndị ọrụ"],
  Search: ["Rechercher", "Bincika", "Ṣàwárí", "Chọọ"],
  Overview: ["Vue d'ensemble", "Taƙaitawa", "Àkópọ̀", "Nchịkọta"],
  Files: ["Fichiers", "Fayiloli", "Fáìlì", "Faịlụ"],
  "File plan": ["Plan de classement", "Tsarin fayiloli", "Ètò fáìlì", "Atụmatụ faịlụ"],
  Batches: ["Lots", "Rukunai", "Àwọn ìdìpọ̀", "Ìgwè"],
  "My scanning": ["Mes numérisations", "Sikanin nawa", "Àwọn sikanì mi", "Ihe m skanụrụ"],
  "Reading scans": ["Lecture des numérisations", "Karanta sikanai", "Kíka àwọn sikanì", "Ịgụ ihe e skanụrụ"],
  "Scanning billing": ["Facturation de la numérisation", "Lissafin kuɗin sikani", "Ìdíyelé sikanì", "Ụgwọ iskan"],
  "Paper disposal": ["Élimination des papiers", "Zubar da takardu", "Pípa ìwé run", "Ịtụfu akwụkwọ"],
  "To the State Archives": ["Vers les Archives de l'État", "Zuwa Ma'ajiyar Jiha", "Sí Ilé Ìpamọ́ Ìpínlẹ̀", "Gaa n'Ebe Nchekwa Steeti"],
  "Army dashboard": ["Tableau de bord de l'Armée", "Dashbod na Soja", "Pátákó Ológun", "Dashbọọdụ Ndị Agha"],
  "Army education": ["Éducation de l'Armée", "Ilimin Soja", "Ẹ̀kọ́ Ológun", "Agụmakwụkwọ Ndị Agha"],
  "Army sponsor": ["Parrain militaire", "Mai ɗaukar nauyi na soja", "Onígbọ̀wọ́ ológun", "Onye nkwado ndị agha"],
  "Wards of personnel": ["Pupilles du personnel", "'Ya'yan ma'aikata", "Àwọn ọmọ òṣìṣẹ́", "Ụmụ ndị ọrụ"],
  Postings: ["Affectations", "Tura aiki", "Ìyànsípò", "Ntinye ọrụ"],
  "NAEC courses": ["Cours NAEC", "Kwasa-kwasan NAEC", "Kọ́ọ̀sì NAEC", "Ọmụmụ NAEC"],
  NACOE: ["NACOE", "NACOE", "NACOE", "NACOE"],
  Monitoring: ["Suivi", "Sa ido", "Àbójútó", "Nlekọta"],
  "Private schools": ["Écoles privées", "Makarantu masu zaman kansu", "Ilé-ìwé aládàáni", "Ụlọ akwụkwọ nkeonwe"],
  Infrastructure: ["Infrastructures", "Ababen more rayuwa", "Ohun amáyédẹrùn", "Akụrụngwa"],
  Repairs: ["Réparations", "Gyaran gine-gine", "Àtúnṣe ilé", "Nrụzi"],
  Inspections: ["Inspections", "Duba makarantu", "Àyẹ̀wò", "Nleta nyocha"],
  Reports: ["Signalements", "Rahotanni", "Àwọn ìròyìn", "Akụkọ"],
  "My record": ["Mon dossier", "Bayanaina", "Àkọsílẹ̀ mi", "Ndekọ m"],
  "My learning": ["Mon apprentissage", "Karatuna", "Ẹ̀kọ́ mi", "Mmụta m"],
  "My children": ["Mes enfants", "'Ya'yana", "Àwọn ọmọ mi", "Ụmụ m"],
  "Behaviour and check-in": ["Comportement et humeur", "Halayya da yadda nake ji", "Ìwà àti bí ara ṣe rí", "Omume na otu m dị"],
  "My support": ["Mon accompagnement", "Taimakona", "Ìrànlọ́wọ́ mi", "Nkwado m"],
  Support: ["Accompagnement", "Taimako", "Ìrànlọ́wọ́", "Nkwado"],
  "School set-up": ["Paramètres de l'école", "Saitin makaranta", "Ètò ilé-ìwé", "Nhazi ụlọ akwụkwọ"],
  Lists: ["Listes", "Jerin sunaye", "Àwọn àkójọ orúkọ", "Ndepụta"],
  "All institutions in scope (search only)": [
    "Tous les établissements (recherche seulement)",
    "Duk cibiyoyi (bincike kawai)",
    "Gbogbo ilé-ẹ̀kọ́ (ìṣàwárí nìkan)",
    "Ụlọ ọrụ niile (ọchụchọ naanị)",
  ],
};

const ORDER: Exclude<Locale, "en">[] = ["fr", "ha", "yo", "ig"];

export const PACKS: Record<Locale, Pack> = Object.fromEntries([
  ["en", {}],
  ...ORDER.map((code, i) => [code, Object.fromEntries(Object.entries(T).map(([en, tr]) => [en, tr[i]]))]),
]) as Record<Locale, Pack>;

export function isLocale(v: string | null | undefined): v is Locale {
  return !!v && LOCALES.some((l) => l.code === v);
}

/** The text in the user's language, or the English if the pack has no translation yet. */
export function translate(locale: string | null | undefined, text: string): string {
  return (isLocale(locale) ? PACKS[locale][text] : undefined) ?? text;
}

/** The platform's default words for the school's terms (the API's TERMS, ADR-068). */
export const TERMS: Record<string, string> = {
  learner: "Learner",
  guardian: "Parent or guardian",
  class: "Class",
  year: "Year",
  term: "Term",
  session: "Session",
  house: "House",
  head: "Head teacher",
  class_teacher: "Class teacher",
  subject: "Subject",
  register: "Register",
  staff: "Staff",
};

/** The school's own word for a term, else the platform's (translated where a pack has it). */
export function termFor(terms: Record<string, string> | undefined, locale: string | null | undefined, key: string): string {
  return terms?.[key] ?? translate(locale, TERMS[key] ?? key);
}
