// 1. Countdown to tip-off
const countdown = document.querySelector("[data-countdown]");

if (countdown) {
  const target = new Date(countdown.dataset.countdown);
  const now = new Date();
  const label = countdown.querySelector(".count");
  const msPerDay = 24 * 60 * 60 * 1000;

  if (target > now) {
    const days = Math.ceil((target - now) / msPerDay);
    label.textContent = days === 1 ? "Tip-off is tomorrow" : `${days} days to tip-off`;
  } else {
    label.textContent = "The season is under way";
  }
}

// 2. Highlight the next game (games with a result have no data-kickoff)
const games = Array.from(document.querySelectorAll("[data-kickoff]"));
const rightNow = new Date();
let nextGame = null;

for (const game of games) {
  const kickoff = new Date(game.dataset.kickoff);

  if (kickoff > rightNow && (nextGame === null || kickoff < new Date(nextGame.dataset.kickoff))) {
    nextGame = game;
  }
}

if (nextGame) {
  nextGame.classList.add("next");
  const tag = nextGame.querySelector(".next-tag");
  if (tag) tag.hidden = false;
}
