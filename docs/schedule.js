const form = document.querySelector("#weights-form");
const featuredRoundInput = document.querySelector("#featured-round");
const consecutiveInput = document.querySelector("#consecutive");
const hostPreferenceInput = document.querySelector("#host-preference");
const enterButton = document.querySelector("#enter-button");
const statusMessage = document.querySelector("#schedule-status");
const homeScreen = document.querySelector("#home-screen");
const resultsScreen = document.querySelector("#results-screen");
const roundList = document.querySelector("#rounds");
const roundTemplate = document.querySelector("#round-template");
const fixtureTemplate = document.querySelector("#fixture-template");
const matchDetails = document.querySelector("#match-details");
const matchDetailsTitle = document.querySelector("#match-details-title");
const detailFields = Object.fromEntries(
  Array.from(matchDetails.querySelectorAll("[data-detail]"), (field) => [field.dataset.detail, field])
);
const rankLabels = matchDetails.querySelectorAll("[data-rank-label]");
const compactLayout = window.matchMedia("(max-width: 760px)");
const points = new Intl.NumberFormat("en", { maximumFractionDigits: 1 });
const seats = new Intl.NumberFormat("en");

let scheduleData;
let selectedFixture;

for (const [input, digits] of [[featuredRoundInput, 0], [consecutiveInput, 0], [hostPreferenceInput, 1]]) {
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

function selectFixture(fixture, game, roundNumber) {
  selectedFixture?.setAttribute("aria-pressed", "false");
  selectedFixture = fixture;
  selectedFixture.setAttribute("aria-pressed", "true");

  const host = scheduleData.teams[game.home];
  const visitor = scheduleData.teams[game.away];
  const { name, city, latitude, longitude, capacity } = host.stadium;
  const unavailable = "Unavailable";
  detailFields.round.textContent = `Round ${roundNumber}`;
  detailFields.home.textContent = game.home;
  detailFields.away.textContent = game.away;
  detailFields.homeRank.textContent = host.previousRank ?? unavailable;
  detailFields.awayRank.textContent = visitor.previousRank ?? unavailable;
  detailFields.stadium.textContent = name || unavailable;
  detailFields.city.textContent = city || unavailable;
  detailFields.capacity.textContent = capacity == null ? unavailable : `${seats.format(capacity)} seats`;
  detailFields.coordinates.textContent = latitude == null || longitude == null
    ? unavailable
    : `${latitude}, ${longitude}`;
}

function renderSchedule(rounds, featuredRound) {
  const content = document.createDocumentFragment();
  const { teams, derbyTeams, rankSeason } = scheduleData;
  for (const label of rankLabels) label.textContent = `${rankSeason} league rank`;
  let count = 0;
  selectedFixture = null;
  for (const round of rounds) {
    const section = roundTemplate.content.cloneNode(true);
    section.querySelector("[data-round]").textContent = `Round ${round.number}`;
    section.querySelector("[data-featured-round]").hidden = round.number !== featuredRound;
    const grid = section.querySelector(".fixture-grid");

    for (const game of round.games) {
      const fixture = fixtureTemplate.content.firstElementChild.cloneNode(true);
      fixture.querySelector("[data-home]").textContent = game.home;
      fixture.querySelector("[data-away]").textContent = game.away;
      fixture.querySelector("[data-stadium]").textContent = teams[game.home].stadium.name || "Unavailable";
      fixture.querySelector("[data-attractiveness]").textContent = points.format(game.attractiveness);
      fixture.classList.toggle("derby", derbyTeams.includes(game.home) && derbyTeams.includes(game.away));
      fixture.addEventListener("click", () => {
        selectFixture(fixture, game, round.number);
        if (compactLayout.matches) {
          matchDetails.scrollIntoView({ block: "start" });
          matchDetailsTitle.focus({ preventScroll: true });
        }
      });
      if (!selectedFixture) selectFixture(fixture, game, round.number);
      grid.append(fixture);
      count += 1;
    }
    content.append(section);
  }
  roundList.replaceChildren(content);
  document.querySelector("#fixture-count").textContent = `${count} matches`;
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const featuredRound = featuredRoundInput.valueAsNumber;
  const consecutive = consecutiveInput.valueAsNumber;
  const hostPreference = hostPreferenceInput.valueAsNumber.toFixed(1);
  enterButton.disabled = true;
  statusMessage.hidden = false;
  statusMessage.textContent = "Loading schedule…";

  try {
    if (!scheduleData) {
      const response = await fetch("./six-team-schedules.json");
      if (!response.ok) throw new Error("Schedule data unavailable");
      scheduleData = await response.json();
    }
    const result = scheduleData.schedules[`${consecutive}|${featuredRound}|${hostPreference}`];
    if (result?.feasibility === "INFEASIBLE") {
      statusMessage.textContent = "No feasible schedule exists for these selections. Try another combination.";
      return;
    }
    if (result?.feasibility === "UNKNOWN") {
      statusMessage.textContent = "The solver did not find a schedule for these selections. Try another combination.";
      return;
    }
    if (!result?.rounds) throw new Error("Selected schedule missing");

    renderSchedule(result.rounds, featuredRound);
    document.querySelector("#selected-featured-round").textContent = featuredRound;
    document.querySelector("#selected-consecutive").textContent = consecutive;
    document.querySelector("#selected-host-preference").textContent = hostPreference;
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

document.querySelector("#back-to-fixture").addEventListener("click", () => {
  selectedFixture?.focus();
});

document.querySelector("#reset-button").addEventListener("click", () => {
  resultsScreen.hidden = true;
  homeScreen.hidden = false;
  window.scrollTo(0, 0);
  featuredRoundInput.focus({ preventScroll: true });
});
