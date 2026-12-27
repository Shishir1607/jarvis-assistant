// "the questions must go on according to the previous responses", or not be there at all). Nothing
// fits -> nothing shows.
const last = (a) => (a.replace(/```[\s\S]*?```/g, " ").trim().match(/[^.!?\n]*\?\s*$/) || [""])[0].trim();

export function followUps(asked, reply, tools = []) {
  const q = (asked || "").toLowerCase(), a = (reply || "").trim(), used = (n) => tools.includes(n);
  if (!a) return [];
  const line = a.match(/try saying: "([^"]+)"\s*$/i);          // showing him off (brain/demo.py)
  if (line) return [line[1], "Skip", "End the show"];
  // He asked something: offer answers to that, and nothing else.
  const ask = last(a);
  if (ask) {
    if (/how did you sleep|sleep well/i.test(ask)) return ["Slept well", "Not enough"];
    const pages = ask.match(/Shall I open (.{2,30}?) or (.{2,30}?)\?$/);     // the pages he found
    if (pages) return [`Open ${pages[1]}`, `Open ${pages[2]}`];
    if (/\bor\b/i.test(ask)) return [];                       // a real choice: his to say
    if (/^(?:sir, )?(?:shall|should|would you like|do you want|want me|may i|can i)\b|\b(?:shall i|should i|would you like|do you want me|want me to)\b/i.test(ask)) return ["Yes, please", "No, thanks"];
    return [];
  }
  if (/\b(sorry|couldn[’']t|could not|unable)\b/i.test(a.slice(0, 120))) return ["Try again"];
  if (used("news_search") || /\b(news|headlines?)\b/.test(q)) return ["Tell me more about the first one", "Any tech news?"];
  if (used("create_document")) return ["Open it", "Make it shorter"];
  if (used("create_presentation")) return ["Open it", "Add one more slide"];
  if (used("set_reminder")) return ["What else is on today?"];
  if (used("check_reminders") && /\d[:.]\d\d/.test(a)) return ["Remind me 30 minutes before"];
  if (/\bjoke|funny\b/.test(q)) return ["Another one"];
  if (/\b(weather|temperature|forecast)\b/.test(q)) return ["And tomorrow?"];
  if (a.length > 330) return ["Make that shorter", "Give me an example"];
  return [];
}
