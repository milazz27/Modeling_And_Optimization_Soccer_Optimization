const form = document.querySelector("#weights-form");
const rivalryInput = document.querySelector("#rivalry");
const consecutiveInput = document.querySelector("#consecutive");
const enterButton = document.querySelector("#enter-button");
const statusMessage = document.querySelector("#schedule-status");
const homeScreen = document.querySelector("#home-screen");
const resultsScreen = document.querySelector("#results-screen");
const matchdays = document.querySelector("#matchdays");
const matchdayTemplate = document.querySelector("#matchday-template");
const fixtureTemplate = document.querySelector("#fixture-template");
const points = new Intl.NumberFormat("en", { maximumFractionDigits: 1 });

let schedules;

for (const [input, digits] of [[rivalryInput, 1], [consecutiveInput, 0]]) {
  const output = document.querySelector(`#${input.id}-value`);
  const update = () => {
    const value = input.valueAsNumber;
    output.value = value.toFixed(digits);
    const percent = 100 * (value - Number(input.min)) / (Number(input.max) - Number(input.min));
    input.style.setProperty("--position", `${percent}%`);
  };
  input.addEventListener("input", update);
  update();
}

function renderSchedule(rounds) {
  const content = document.createDocumentFragment();
  let count = 0;
  for (const round of rounds) {
    const matchday = matchdayTemplate.content.cloneNode(true);
    matchday.querySelector("[data-matchday]").textContent = `Matchday ${round.number}`;
    matchday.querySelector("[data-bye]").textContent = round.bye;
    const grid = matchday.querySelector(".fixture-grid");

    for (const game of round.games) {
      const fixture = fixtureTemplate.content.cloneNode(true);
      fixture.querySelector("[data-home]").textContent = game.home;
      fixture.querySelector("[data-away]").textContent = game.away;
      fixture.querySelector("[data-stadium]").textContent = game.stadium;
      fixture.querySelector("[data-attractiveness]").textContent = points.format(game.attractiveness);
      grid.append(fixture);
      count += 1;
    }
    content.append(matchday);
  }
  matchdays.replaceChildren(content);
  document.querySelector("#fixture-count").textContent = `${count} matches`;
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const rivalry = rivalryInput.valueAsNumber.toFixed(1);
  const consecutive = consecutiveInput.valueAsNumber.toFixed(0);
  enterButton.disabled = true;
  statusMessage.hidden = false;
  statusMessage.textContent = "Loading schedule…";

  try {
    if (!schedules) {
      const response = await fetch("./schedules.json");
      if (!response.ok) throw new Error("Schedule data unavailable");
      schedules = await response.json();
    }
    const rounds = schedules[`${rivalry}|${consecutive}`];
    if (!rounds) throw new Error("Selected schedule missing");

    renderSchedule(rounds);
    document.querySelector("#selected-rivalry").textContent = rivalry;
    document.querySelector("#selected-consecutive").textContent = consecutive;
    statusMessage.hidden = true;
    homeScreen.hidden = true;
    resultsScreen.hidden = false;
    window.scrollTo(0, 0);
    document.querySelector("#schedule-title").focus({ preventScroll: true });
  } catch {
    statusMessage.textContent = "The selected schedule couldn't load. Try again.";
  } finally {
    enterButton.disabled = false;
  }
});

document.querySelector("#reset-button").addEventListener("click", () => {
  resultsScreen.hidden = true;
  homeScreen.hidden = false;
  window.scrollTo(0, 0);
  rivalryInput.focus({ preventScroll: true });
});
