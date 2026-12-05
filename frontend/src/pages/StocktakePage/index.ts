// `FileHere` is not here on purpose: the station imports this barrel, and
// `FileHere` makes a bulk write a station may not. The member's route imports
// it from `./FileHere`.
export { default } from "./StocktakePage";
