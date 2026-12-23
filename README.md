# PhoneWords

Find vanity-number ideas locally in your browser. Open `index.html` directly; no
installation, server, or internet connection is required.

Enter a phone number containing 3–15 digits and select **Find phone words**.
The app uses a small built-in vocabulary and the standard telephone keypad.
Add your own words (such as business names) to expand the matches. Words can
replace any matching part of the number, including multiple parts; digits 0
and 1 and the original formatting are preserved. Up to 100 ideas are shown,
ranked by how many digits are replaced by letters. The vocabulary is not an
exhaustive dictionary. No data leaves your device.

To run the tests with Node.js:

```sh
node --test phonewords.test.js
```