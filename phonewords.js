(function (root) {
  'use strict';

  const words = `ace act air all art auto bake bank bar beauty best big bike blue boat book
    boss box boy buy call care cars cash cat clean club code cold cool cook cop copy
    cure cut dance deal dental desk dial dog door dream drive dry eat easy elite energy
    express eye face fair family fast fix floor flower flowers food fresh fun game gas get
    gift gifts glass go gold good green grow guide gym hair handy happy health help
    home homes hope hot house ice idea ink job joy key kids king kitchen law lawn
    legal life light limo line link list live loan local lock love mail man map market
    media med meet menu move music nails new news nice office oil one pack paint park
    party pet pets phone photo pizza place plan play plus power print pro real rent repair
    rest ride road rock roof room safe sale save school shop smile snow spa star store
    style sun tax team tech tent time tire top tour tow town tree trip truck trust tune
    vet video view wash water way web win wine wise wood work world yes you`.split(/\s+/);

  const keypad = {
    a: '2', b: '2', c: '2', d: '3', e: '3', f: '3', g: '4', h: '4', i: '4',
    j: '5', k: '5', l: '5', m: '6', n: '6', o: '6', p: '7', q: '7', r: '7',
    s: '7', t: '8', u: '8', v: '8', w: '9', x: '9', y: '9', z: '9'
  };
  const limit = 100;

  function findMatches(number, extraWords = '') {
    const input = number.trim();
    if (!/^\+?[\d\s().-]+$/.test(input)) {
      throw new Error('Enter a phone number using digits and standard formatting only.');
    }
    const digits = input.replace(/\D/g, '');
    if (digits.length < 3 || digits.length > 15) {
      throw new Error('Enter a phone number containing 3 to 15 digits.');
    }

    const custom = extraWords.slice(0, 5000).toLowerCase().split(/[^a-z]+/);
    const entries = [...new Set(words.concat(custom))]
      .filter(word => word.length >= 3 && word.length <= digits.length)
      .map(word => ({ word: word.toUpperCase(), digits: [...word].map(letter => keypad[letter]).join('') }))
      .filter(entry => digits.includes(entry.digits));

    // Keep only the best suffixes at each position to bound work for long numbers.
    const suffixes = Array.from({ length: digits.length + 1 }, () => []);
    suffixes[digits.length] = [{ text: '', score: 0 }];
    for (let i = digits.length - 1; i >= 0; i--) {
      const candidates = suffixes[i + 1].map(suffix => ({
        text: digits[i] + suffix.text, score: suffix.score
      }));
      for (const entry of entries) {
        if (digits.startsWith(entry.digits, i)) {
          for (const suffix of suffixes[i + entry.digits.length]) {
            candidates.push({ text: entry.word + suffix.text, score: entry.word.length + suffix.score });
          }
        }
      }
      candidates.sort((a, b) => b.score - a.score || a.text.localeCompare(b.text));
      suffixes[i] = [...new Map(candidates.map(candidate => [candidate.text, candidate])).values()].slice(0, limit);
    }

    return suffixes[0].filter(candidate => candidate.score > 0).map(candidate => {
      let index = 0;
      return input.replace(/\d/g, () => candidate.text[index++]);
    });
  }

  const api = { findMatches };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.PhoneWords = api;
})(globalThis);
