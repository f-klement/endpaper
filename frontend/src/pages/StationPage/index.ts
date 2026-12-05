// The station alone. Its enrolment and ended screens are drawn before a session
// is known, so `app/App.tsx` imports them from their own modules and opens this
// barrel lazily: taken from here, they would bring the station into every load.
// The catalogue and the message are the Lectern's, which is loaded lazily too.
export { default } from "./StationPage";
export { default as Catalogue } from "./components/Catalogue";
export { default as StationMessage } from "./components/StationMessage";
