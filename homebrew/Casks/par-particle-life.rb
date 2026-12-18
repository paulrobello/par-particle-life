cask "par-particle-life" do
arch arm: "aarch64", intel: "x86_64"

version "0.4.0"
sha256 arm:   "8e394e4b00278c8d0b4fa8607ce4847f1fbcbb7404773b167bc66b9ec50a9d3a",
       intel: "b9f4f5043240af301a983c4400962936b79d55712fe9906595c87976ff8611f5"

url "https://github.com/paulrobello/par-particle-life/releases/download/v#{version}/par-particle-life-macos-#{arch}.zip"
name "par-particle-life"
desc "GPU-accelerated particle life simulation in Rust"
homepage "https://github.com/paulrobello/par-particle-life"

depends_on macos: ">= :catalina"

livecheck do
  url :homepage
  strategy :github_latest
end

app "par-particle-life.app"

zap trash: [
  "~/Library/Application Support/par-particle-life",
  "~/Library/Preferences/com.paulrobello.par-particle-life.plist",
  "~/Library/Saved Application State/com.paulrobello.par-particle-life.savedState",
]
end
