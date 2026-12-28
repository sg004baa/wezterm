#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 2 ]]; then
  echo "usage: $0 vX.Y.Z archive.tar.gz" >&2
  exit 2
fi

tag=$1
archive=$2
if [[ ! $tag =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  echo "invalid release tag: $tag" >&2
  exit 2
fi

version=${tag#v}
sha256=$(sha256sum -- "$archive" | awk '{print $1}')

cat <<FORMULA
class WeztermCli < Formula
  desc "WezTerm command-line client for Linux"
  homepage "https://wezterm.org/"
  url "https://github.com/sg004baa/wezterm/releases/download/${tag}/wezterm-cli-x86_64-unknown-linux-gnu.tar.gz"
  version "${version}"
  sha256 "${sha256}"
  license "MIT"

  depends_on "openssl@3"

  def install
    odie "WezTerm CLI requires Linux x86_64" unless OS.linux? && Hardware::CPU.intel?
    bin.install "wezterm"
  end

  test do
    system "#{bin}/wezterm", "--version"
  end
end
FORMULA
