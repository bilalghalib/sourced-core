import { demoData } from './demo-data.js';
import { checkQuote } from './quote-check.js';

const byId = (id) => document.getElementById(id);
const stages = demoData.snapshots;
const stageLabels = ['Keep the words', 'Propose a reading', 'Review and depend', 'Correct the reading', 'Revise the source'];
let currentStage = 0;

function node(tag, className, value) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (value !== undefined) element.textContent = value;
  return element;
}

const stageButtons = stages.map((stage, index) => {
  const button = node('button', '', stageLabels[index]);
  button.type = 'button';
  button.addEventListener('click', () => renderStage(index));
  byId('stage-nav').append(button);
  return button;
});

function renderStage(index) {
  currentStage = index;
  const stage = stages[index];
  stageButtons.forEach((button, i) => {
    if (i === index) button.setAttribute('aria-current', 'step');
    else button.removeAttribute('aria-current');
  });
  byId('stage-counter').textContent = `Stage ${index + 1} of ${stages.length}`;
  byId('stage-title').textContent = stage.title;
  byId('stage-description').textContent = stage.description;
  byId('original-quote').textContent = `“${stage.original_quote}”`;
  byId('revision-note').hidden = stage.source_text === stage.original_quote;
  byId('current-source').textContent = stage.source_text;
  byId('claim-count').textContent = `${stage.records.length} stored`;
  const claims = byId('claims');
  claims.replaceChildren();
  if (!stage.records.length) {
    claims.append(node('p', 'empty-state', 'No claim has been made. The source remains available for an interpretation you can inspect.'));
  }
  for (const record of stage.records) {
    const card = node('article', 'claim-card');
    const heading = node('div', 'claim-heading');
    const status = record.stale ? 'stale' : record.state;
    heading.append(node('span', 'small-label', record.cites.length ? 'Dependent plan' : 'Availability claim'));
    heading.append(node('span', `tag ${status}`, status === 'guessed' ? 'Unreviewed guess' : status[0].toUpperCase() + status.slice(1)));
    card.append(heading, node('p', 'claim-wording', record.wording));
    let note;
    if (record.stale) note = 'Retained in the record; excluded from the default read.';
    else if (record.state === 'guessed') note = 'Linked to the quote; excluded from the default read.';
    else if (record.cites.length) note = 'Cites the availability claim. Core can track this dependency.';
    else note = 'The exact quote is still linked. Use scope: private within this shared record.';
    card.append(node('p', 'claim-note', note));
    if (record.reviews.length) {
      const history = record.reviews.map((review) => `${review.who}: ${review.decision}${review.corrected_value ? ` to “${review.corrected_value}”` : ''}`).join(' · ');
      card.append(node('p', 'claim-history', `Review history — ${history}`));
    }
    claims.append(card);
  }
  byId('default-read').textContent = JSON.stringify(stage.default_read, null, 2);
  byId('stage-code').textContent = stage.code;
  byId('refusal').hidden = !stage.refused_use;
  byId('refusal').textContent = stage.refused_use ? 'Project use refused: the interpretation has not been reviewed.' : '';
  byId('previous-stage').disabled = index === 0;
  byId('next-stage').textContent = index === stages.length - 1 ? 'Start again' : 'Next stage';
  byId('step-position').textContent = `${index + 1} / ${stages.length}`;
}

byId('previous-stage').addEventListener('click', () => renderStage(Math.max(0, currentStage - 1)));
byId('next-stage').addEventListener('click', () => renderStage((currentStage + 1) % stages.length));
byId('try-correction').addEventListener('click', () => {
  renderStage(3);
  byId('walkthrough').scrollIntoView({ behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth' });
});
renderStage(0);

const exampleSource = 'I can meet Friday this week. Please do not book a recurring meeting. Ask again next week.';
const presets = {
  exact: 'I can meet Friday this week.',
  normalised: 'i CAN meet friday this week',
  near: 'Please book a recurring meeting.',
  stitched: 'I can meet Friday this week... Ask again next week.',
  not_found: 'The committee unanimously approved a swimming pool.',
};
const descriptions = {
  exact: 'The proposed words appear as a verbatim substring of the source.',
  normalised: 'The word sequence matches after normalisation. The returned quotation uses the original source text.',
  near: 'Some words differ. The result below is cut from the source, not silently rewritten to match the proposal.',
  stitched: 'The proposal joins separate passages. Core returns each passage separately.',
  not_found: 'No qualifying match was found at this checker’s threshold. No quotation is returned.',
};
const outcomeNames = { exact: 'Exact match', normalised: 'Normalised match', near: 'Near match — review the difference', stitched: 'Separate passages', not_found: 'Not found' };

function runQuoteCheck(event) {
  if (event) event.preventDefault();
  const source = byId('source-input').value;
  const proposed = byId('proposed-input').value;
  const result = checkQuote(source, proposed);
  const container = byId('quote-result');
  container.replaceChildren();
  const top = node('div', 'result-top');
  top.append(node('h3', '', outcomeNames[result.outcome]));
  const kind = result.outcome === 'near' || result.outcome === 'not_found' ? 'guessed' : 'neutral';
  top.append(node('span', `tag ${kind}`, result.outcome));
  container.append(top, node('p', 'result-summary', descriptions[result.outcome]));
  for (const [index, quote] of result.quotes.entries()) {
    const item = node('div', 'matched-quote');
    item.append(node('blockquote', '', quote.text));
    item.append(node('p', '', `Source passage ${index + 1} · JavaScript character offsets ${quote.start_char}–${quote.end_char} (end exclusive)`));
    container.append(item);
  }
  if (result.diff) container.append(node('p', 'quote-diff', result.diff));
  if (result.outcome === 'near') container.append(node('p', 'field-note', `Text similarity: ${Math.round(result.similarity * 100)}%. This is a string-comparison score, not a confidence in truth.`));
}

document.querySelectorAll('[data-preset]').forEach((button) => {
  button.addEventListener('click', () => {
    byId('source-input').value = exampleSource;
    byId('proposed-input').value = presets[button.dataset.preset];
    document.querySelectorAll('[data-preset]').forEach((other) => other.setAttribute('aria-pressed', String(other === button)));
    runQuoteCheck();
  });
});
byId('source-input').value = exampleSource;
byId('proposed-input').value = presets.exact;
document.querySelector('[data-preset="exact"]').setAttribute('aria-pressed', 'true');
byId('quote-form').addEventListener('submit', runQuoteCheck);
for (const input of [byId('source-input'), byId('proposed-input')]) {
  input.addEventListener('input', () => document.querySelectorAll('[data-preset]').forEach((button) => button.setAttribute('aria-pressed', 'false')));
}
runQuoteCheck();
