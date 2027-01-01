// words.js: the plain words the page uses for what Jarvis is doing.
const TOOLS = {
  web_search: "Searching the web", news_search: "Reading the news", read_file: "Reading your file",
  find_on_laptop: "Looking on your laptop", search_brain: "Looking through your files",
  summarize_folder: "Going through that folder", list_dir: "Looking in that folder",
  analyse_screen: "Looking at your screen", set_reminder: "Setting your reminder",
  check_reminders: "Checking your reminders", check_inbox: "Checking your inbox",
  create_document: "Writing your document", create_presentation: "Making your slides",
  open_slide_maker: "Opening the slide maker", open_app_or_folder: "Opening it",
  close_app_or_window: "Closing it", run_command: "Running that", write_file: "Writing the file",
  draft_email: "Drafting the email", youtube_videos: "Finding videos", play_music: "Finding your song", music_control: "Checking the music", light_strip: "Checking the lights", pilot: "Using the app", ask_claude: "Asking Claude", weather: "Checking the weather", calendar: "Checking your calendar", clipboard: "Reading what you copied", power: "Laptop power", routine: "Running your routine", controls: "Setting the laptop", reminder: "Your reminders", laptop: "Checking the laptop",
  brief: "Putting your morning together", timer: "Setting the clock", browser: "Using your browser",
};
export function doing(state, tool) {
  if (tool) return TOOLS[tool] || "Working on it";
  return { idle: "Ready", listening: "Listening", thinking: "Thinking", speaking: "Speaking",
           offline: "Looking for your laptop" }[state] || "Ready";
}
export function hello(now = new Date()) {
  const h = now.getHours();
  return h < 5 ? "Still up, sir?" : h < 12 ? "Good morning, sir." : h < 17 ? "Good afternoon, sir." : "Good evening, sir.";
}
export const STARTERS = ["What’s on today?", "Read me the news", "Check my reminders", "Tell me a joke"];
/** Long answers, lists and code are for reading, so they get the wide page. */
export const isLong = (t) => !!t && (t.length > 330 || /```|^\s*(?:[-*•]|\d+[.)])\s/m.test(t));
