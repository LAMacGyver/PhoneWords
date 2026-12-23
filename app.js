'use strict';

const form = document.getElementById('converter');
const results = document.getElementById('results');
const matches = document.getElementById('matches');
const message = document.getElementById('message');

form.addEventListener('submit', event => {
  event.preventDefault();
  results.hidden = false;
  matches.replaceChildren();

  try {
    const found = PhoneWords.findMatches(form.elements.number.value, form.elements.words.value);
    message.textContent = found.length
      ? `${found.length === 100 ? 'Showing the top 100' : `Found ${found.length}`} ${found.length === 1 ? 'idea' : 'ideas'}.`
      : 'No matches found. Try adding your own words above.';
    for (const match of found) {
      const item = document.createElement('li');
      item.textContent = match;
      matches.appendChild(item);
    }
  } catch (error) {
    message.textContent = error.message;
  }
});
