export type Lang = "ne" | "en";

const STRINGS = {
  title: { en: "HimSat Engine", ne: "हिमस्याट इन्जिन" },
  subtitle: { en: "Glaciers, lakes and slopes watched from space", ne: "अन्तरिक्षबाट हिमनदी, हिमताल र भिरको अनुगमन" },
  live: { en: "Live", ne: "प्रत्यक्ष" },
  hindcast: { en: "Hindcast", ne: "पुनरावलोकन" },
  admin: { en: "Admin", ne: "प्रशासन" },
  alerts: { en: "Alerts", ne: "सूचनाहरू" },
  activeAlerts: { en: "Active alerts", ne: "सक्रिय सूचनाहरू" },
  noAlerts: { en: "No active alerts. This does not mean that there is no danger.", ne: "अहिले कुनै सक्रिय सूचना छैन। यसको अर्थ खतरा छैन भन्ने होइन।" },
  lowNote: {
    en: "“Low” means that the satellites saw no sign of danger. It does not mean safe: before the collapse of 26 August 2026 the source was rated Low, and HimSat gave no warning.",
    ne: "“न्यून” भनेको स्याटेलाइटले खतराको संकेत देखेन भन्ने हो, सुरक्षित छ भन्ने होइन। २६ अगस्ट २०२६ को घटनाअघि त्यसको स्रोतलाई न्यून भनिएको थियो र हिमस्याटले चेतावनी दिएको थिएन।",
  },
  lastCheck: { en: "Last completed check", ne: "पछिल्लो पूरा भएको जाँच" },
  notRunning: {
    en: "Monitoring is not up to date. No alerts here does not mean no danger.",
    ne: "अनुगमन अद्यावधिक छैन। यहाँ सूचना नहुनुको अर्थ खतरा छैन भन्ने होइन।",
  },
  noServer: {
    en: "The server cannot be reached. What you see here may be out of date.",
    ne: "सर्भरसँग सम्पर्क हुन सकेन। यहाँ देखिएको जानकारी पुरानो हुन सक्छ।",
  },
  never: { en: "never", ne: "कहिल्यै भएको छैन" },
  retry: { en: "Try again", ne: "फेरि प्रयास गर्नुहोस्" },
  more: { en: "more", ne: "थप" },
  evidence: { en: "Image of", ne: "तस्बिरको समय" },
  sites: { en: "Monitored sites", ne: "अनुगमित स्थलहरू" },
  site: { en: "Site", ne: "स्थल" },
  about: { en: "About", ne: "बारेमा" },
  risk: { en: "Risk", ne: "जोखिम" },
  high: { en: "High", ne: "उच्च" },
  medium: { en: "Medium", ne: "मध्यम" },
  low: { en: "Low", ne: "न्यून" },
  unknown: { en: "Not assessed", ne: "मूल्याङ्कन बाँकी" },
  why: { en: "What the satellites show", ne: "स्याटेलाइटले के देखायो" },
  downstream: { en: "Downstream at risk", ne: "तल्लो तटीय क्षेत्रमा जोखिम" },
  arrival: { en: "earliest arrival", ne: "सबैभन्दा छिटो पुग्ने समय" },
  minutes: { en: "min", ne: "मिनेट" },
  km: { en: "km", ne: "कि.मि." },
  elevation: { en: "Elevation", ne: "उचाइ" },
  area: { en: "Area", ne: "क्षेत्रफल" },
  assessed: { en: "Assessed", ne: "मूल्याङ्कन" },
  velocity: { en: "Downslope velocity (m/day)", ne: "ओरालोतर्फको गति (मिटर/दिन)" },
  lakeArea: { en: "Lake area (km²)", ne: "तालको क्षेत्रफल (वर्ग कि.मि.)" },
  insarVelocity: { en: "InSAR line-of-sight motion (mm/month)", ne: "इनसार दृष्टिरेखा गति (मिलिमिटर/महिना)" },
  riskHistory: { en: "Risk score", ne: "जोखिम अंक" },
  close: { en: "Close", ne: "बन्द" },
  basemap: { en: "Basemap", ne: "आधार नक्सा" },
  map: { en: "Map", ne: "नक्सा" },
  satellite: { en: "Satellite", ne: "स्याटेलाइट" },
  layers: { en: "Layers", ne: "तहहरू" },
  slopeMotion: { en: "Slope motion and change (experimental)", ne: "भिरालो जमिनको चाल र परिवर्तन (परीक्षणमा)" },
  slopeAlarm: { en: "Unusual motion in the last 30 days", ne: "पछिल्लो ३० दिनमा असामान्य चाल" },
  slopeChanged: { en: "Unusual surface change in the last 30 days", ne: "पछिल्लो ३० दिनमा सतहमा असामान्य परिवर्तन" },
  slopeQuiet: { en: "Nothing unusual measured", ne: "असामान्य केही मापन भएको छैन" },
  slopeSlip: { en: "Downslope motion beyond the usual", ne: "सामान्यभन्दा बढी ओरालो चाल" },
  slopeScore: { en: "Motion score / alarm threshold", ne: "चालको अंक / चेतावनी सीमा" },
  slopeChangeScore: { en: "Surface change score / threshold", ne: "सतह परिवर्तनको अंक / सीमा" },
  slopeNote: {
    en: "Experimental. In tests on past failures this layer missed every one that could test it. False alarms are common, and a quiet slope is not a safe slope.",
    ne: "परीक्षणमा छ। विगतका पहिरोमा गरिएका परीक्षणमा यो तहले जाँच्न मिल्ने एउटै पनि पहिरो पहिल्यै देखाउन सकेन। गलत संकेत धेरै हुन्छन्, र शान्त देखिएको भिरालो सुरक्षित हुन्छ भन्ने छैन।",
  },
  lastLook: { en: "Last image", ne: "पछिल्लो तस्बिर" },
  changes: { en: "Recent surface changes", ne: "हालैका सतह परिवर्तन" },
  potentiallyDangerous: { en: "Potentially dangerous (no recent change observed)", ne: "सम्भावित खतरनाक (हालै परिवर्तन देखिएको छैन)" },
  issued: { en: "Issued", ne: "जारी" },
  leadTime: { en: "lead time", ne: "अग्रिम समय" },
  beforeEvent: { en: "before the event", ne: "घटनाभन्दा पहिले" },
  afterEvent: { en: "after the event", ne: "घटनापछि" },
  event: { en: "Event", ne: "घटना" },
  play: { en: "Play", ne: "चलाउनुहोस्" },
  pause: { en: "Pause", ne: "रोक्नुहोस्" },
  selectHindcast: { en: "Select a hindcast", ne: "पुनरावलोकन छान्नुहोस्" },
  noHindcasts: { en: "No hindcast reports yet. Run `himsat hindcast …`.", ne: "पुनरावलोकन प्रतिवेदन छैन।" },
  emergency: { en: "Emergency: 100 (Nepal Police)", ne: "आपतकालीन सम्पर्क: १०० (नेपाल प्रहरी)" },
  disclaimer: {
    en: "Automatic satellite monitoring, not an official warning. Always follow instructions from local authorities.",
    ne: "यो स्याटेलाइटमा आधारित स्वचालित अनुगमन हो, आधिकारिक चेतावनी होइन। सधैं स्थानीय प्रशासनको निर्देशन पालना गर्नुहोस्।",
  },
  aboutText: {
    en: "HimSat watches Himalayan glaciers, glacial lakes and steep ice/rock slopes with free Copernicus Sentinel-1 radar (sees through clouds) and Sentinel-2 optical images. It maps lakes, measures how fast ice and rock are moving, detects fresh landslide and avalanche scars, traces the downstream flood path, and issues bilingual alerts when observed change makes a site dangerous. It cannot see every danger: it gave no warning before the Rasuwa event of 26 August 2026. No alert does not mean safe.",
    ne: "हिमस्याटले निःशुल्क कोपर्निकस सेन्टिनेल-१ राडार (बादल छेडेर हेर्न सक्ने) र सेन्टिनेल-२ तस्बिर प्रयोग गरी हिमालका हिमनदी, हिमताल र ठाडा हिउँ-चट्टानका भिरहरूको अनुगमन गर्छ। यसले ताल नक्साङ्कन, हिउँ र चट्टानको गति मापन, नयाँ पहिरो पहिचान, बाढीको बाटो र तल्लो तटीय जोखिम विश्लेषण गरी खतरा देखिँदा नेपाली र अङ्ग्रेजीमा सूचना जारी गर्छ। यसले सबै खतरा देख्न सक्दैन: २६ अगस्ट २०२६ को रसुवा घटनाअघि यसले चेतावनी दिएको थिएन। सूचना नहुनुको अर्थ सुरक्षित छ भन्ने होइन।",
  },
  apiKey: { en: "Admin API key", ne: "प्रशासन API कुञ्जी" },
  reviewQueue: { en: "Alerts waiting for review", ne: "समीक्षाको पर्खाइमा रहेका सूचनाहरू" },
  approve: { en: "Approve & send", ne: "स्वीकृत गरी पठाउनुहोस्" },
  cancel: { en: "Cancel", ne: "रद्द गर्नुहोस्" },
  officer: { en: "Duty officer name", ne: "कर्तव्यरत अधिकारीको नाम" },
  subscribers: { en: "Alert recipients", ne: "सूचना पाउनेहरू" },
  addSubscriber: { en: "Add recipient", ne: "सूचना पाउने व्यक्ति वा संस्था थप्नुहोस्" },
  save: { en: "Save", ne: "सुरक्षित गर्नुहोस्" },
  runs: { en: "Pipeline runs", ne: "प्रणाली सञ्चालन" },
  runNow: { en: "Run now", ne: "अहिले चलाउनुहोस्" },
  error: { en: "Something went wrong", ne: "केही समस्या भयो" },
  legend: { en: "Legend", ne: "सङ्केत" },
  evaluation: { en: "Evaluation", ne: "मूल्याङ्कन" },
  warnedYes: { en: "Warned before the event", ne: "घटनाअघि चेतावनी दिइयो" },
  warnedNo: { en: "No warning near the source before the event", ne: "घटनाअघि स्रोत नजिक चेतावनी दिइएन" },
  otherAlerts: { en: "Alerts at other sites before the event (probably false)", ne: "घटनाअघि अन्य स्थलका सूचना (सम्भवतः गलत)" },
  autoSent: { en: "By default an officer reviews every alert before it is sent", ne: "पूर्वनिर्धारित रूपमा हरेक सूचना पठाउनुअघि अधिकारीले समीक्षा गर्छन्" },
  elsewhere: { en: "at another site: probably a false alarm", ne: "अर्कै स्थलमा: सम्भवतः गलत सूचना" },
  firstAlertAfter: { en: "First alert after the event", ne: "घटनापछिको पहिलो सूचना" },
  days: { en: "days", ne: "दिन" },
  hours: { en: "h", ne: "घण्टा" },
  detectedAfter: { en: "First image with a change near the source", ne: "स्रोत नजिक परिवर्तन देखिएको पहिलो तस्बिर" },
  earlierPasses: { en: "Earlier images with a similar change", ne: "यस्तै परिवर्तन देखिएका अघिल्ला तस्बिर" },
  hoursAfter: { en: "h after the event", ne: "घण्टापछि" },
  hoursBefore: { en: "h before", ne: "घण्टाअघि" },
  dataTable: { en: "Show data", ne: "तथ्याङ्क हेर्नुहोस्" },
  searchSites: { en: "Search sites by name or code", ne: "नाम वा कोडले स्थल खोज्नुहोस्" },
  flowPath: { en: "Flood path (selected site)", ne: "बाढीको बाटो (छानिएको स्थल)" },
  exposedPlace: { en: "Place at risk, with arrival time", ne: "जोखिममा रहेको स्थान र पुग्ने समय" },
  eventSource: { en: "Event source", ne: "घटनाको स्रोत" },
  radarChange: { en: "Surface change (radar or optical)", ne: "सतह परिवर्तन (राडार वा अप्टिकल)" },
  approveSure: { en: "Send this alert to all matching subscribers now?", ne: "यो सूचना सम्बन्धित सबैलाई अहिले नै पठाउने हो?" },
  approveOld: { en: "This alert has run out. Send it all the same, to all matching subscribers?", ne: "यो सूचनाको अवधि सकिएको छ। तैपनि सम्बन्धित सबैलाई पठाउने हो?" },
  ranOut: { en: "This alert has run out: its evidence is old. Check the site before you send it.", ne: "यो सूचनाको अवधि सकिएको छ: प्रमाण पुरानो भइसक्यो। पठाउनुअघि स्थल जाँच्नुहोस्।" },
  sentUnsure: { en: "no answer (may have arrived)", ne: "उत्तर आएन (पुगेको हुन सक्छ)" },
  sentOk: { en: "sent", ne: "पठाइयो" },
  sentFailed: { en: "failed", ne: "असफल" },
  sentSkipped: { en: "skipped (channel not set up)", ne: "छोडियो (माध्यम तयार छैन)" },
  sentNobody: { en: "The alert reached NOBODY. Warn people another way.", ne: "सूचना कसैलाई पुगेन। अर्को माध्यमबाट सचेत गराउनुहोस्।" },
  fName: { en: "Name", ne: "नाम" },
  fOrg: { en: "Organisation type", ne: "संस्थाको प्रकार" },
  fLang: { en: "Language", ne: "भाषा" },
  fPhone: { en: "Phone (SMS)", ne: "फोन (एसएमएस)" },
  fEmail: { en: "E-mail", ne: "इमेल" },
  fHook: { en: "Webhook address", ne: "वेबहुक ठेगाना" },
  fLevel: { en: "Lowest level to receive", ne: "प्राप्त गर्ने न्यूनतम स्तर" },
  noMatch: { en: "No matching sites.", ne: "मिल्ने स्थल भेटिएन।" },
  kind_glacial_lake: { en: "Glacial lake", ne: "हिमताल" },
  kind_glacier: { en: "Glacier", ne: "हिमनदी" },
  kind_slope: { en: "Unstable ice/rock slope", ne: "अस्थिर हिउँ-चट्टान भिर" },
  kind_barrier_lake: { en: "Landslide-dammed lake", ne: "पहिरोले थुनिएको ताल" },
  kind_landslide: { en: "Landslide / mass movement", ne: "पहिरो" },
  kind_town: { en: "Town", ne: "सहर" },
  kind_settlement: { en: "Settlement", ne: "बस्ती" },
  kind_hydropower: { en: "Hydropower plant", ne: "जलविद्युत आयोजना" },
  kind_dam: { en: "Dam or weir", ne: "बाँध" },
  kind_border_crossing: { en: "Border crossing", ne: "नाका" },
  kind_bridge: { en: "Bridge", ne: "पुल" },
  kind_school: { en: "School", ne: "विद्यालय" },
  kind_health: { en: "Health facility", ne: "स्वास्थ्य संस्था" },
  kind_tourism: { en: "Lodge or hotel", ne: "होटल/लज" },
  kind_police: { en: "Police post", ne: "प्रहरी चौकी" },
  kind_government: { en: "Government office", ne: "सरकारी कार्यालय" },
} as const;

export type Key = keyof typeof STRINGS;

let lang: Lang = (() => {
  try {
    const v = localStorage.getItem("himsat.lang");
    if (v === "en" || v === "ne") return v;
  } catch {
    /* storage unavailable */
  }
  return navigator.language?.startsWith("ne") ? "ne" : "en";
})();

export function getLang(): Lang {
  return lang;
}

export function setLang(l: Lang): void {
  lang = l;
  document.documentElement.lang = l;
  try {
    localStorage.setItem("himsat.lang", l);
  } catch {
    /* ignore */
  }
}

export function t(k: Key): string {
  return STRINGS[k][lang];
}

const NE_DIGITS = "०१२३४५६७८९";
export function num(v: number | null | undefined, digits = 0): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "–";
  const s = v.toFixed(digits);
  return lang === "ne" ? s.replace(/[0-9]/g, (d) => NE_DIGITS[Number(d)]) : s;
}

// Written out here because many browsers have no Nepali locale and would mix in English month names.
const MONTHS: Record<Lang, string[]> = {
  en: ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
  ne: ["जनवरी", "फेब्रुअरी", "मार्च", "अप्रिल", "मे", "जुन", "जुलाई", "अगस्ट", "सेप्टेम्बर", "अक्टोबर", "नोभेम्बर", "डिसेम्बर"],
};
const NPT_MS = (5 * 60 + 45) * 60_000;
const digits = (s: string): string => (lang === "ne" ? s.replace(/[0-9]/g, (d) => NE_DIGITS[Number(d)]) : s);

/** Date in Nepal time, wherever the reader is. */
export function fmtDate(ms: number): string {
  const d = new Date(ms + NPT_MS);
  return `${digits(String(d.getUTCDate()))} ${MONTHS[lang][d.getUTCMonth()]} ${digits(String(d.getUTCFullYear()))}`;
}

export function fmtTime(iso: string | null | undefined): string {
  const ms = iso ? Date.parse(iso) : NaN;
  if (Number.isNaN(ms)) return "–";
  const hm = new Date(ms + NPT_MS).toISOString().slice(11, 16);
  return `${fmtDate(ms)}, ${digits(hm)} ${lang === "ne" ? "नेपाली समय" : "NPT"}`;
}

/** "38 days" or "26 h". */
export function fmtSpan(hours: number): string {
  return hours >= 48 ? `${num(hours / 24, hours < 240 ? 1 : 0)} ${t("days")}` : `${num(hours)} ${t("hours")}`;
}

export function kindLabel(kind: string): string {
  const k = `kind_${kind}` as Key;
  return k in STRINGS ? t(k) : kind;
}

export function levelLabel(level: string): string {
  return (["high", "medium", "low"] as const).includes(level as "high") ? t(level as "high") : t("unknown");
}
