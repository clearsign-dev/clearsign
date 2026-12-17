# Check the release dependency chain with Ruby's standard YAML reader.
# This is a regression check, not a sandbox or a general workflow linter.
require "yaml"

def jobs(file)
  path = File.expand_path("../.github/workflows/#{file}.yml", __dir__)
  YAML.safe_load(File.read(path)).fetch("jobs")
end

def require_gate(ok, description)
  abort "Release gate changed: #{description}" unless ok
end

def required_step(job, command)
  steps = job.fetch("steps")
  matches = steps.each_index.select do |i|
    steps[i].fetch("run", "").lines.map(&:strip).include?(command)
  end
  require_gate(matches.size == 1, command)
  step = steps.fetch(matches.first)
  require_gate(!step.key?("if") && !step.key?("continue-on-error"), command)
  require_gate(step.fetch("run").lines.first.strip == "set -euo pipefail", command)
  matches.first
end

release = jobs("release")
tag = "startsWith(github.ref, 'refs/tags/v')"
{
  "validate" => [],
  "build" => ["validate"],
  "desktop" => ["validate"],
  "reproducible" => ["validate"],
  "artifacts" => %w[validate build reproducible desktop],
  "signer-image" => ["validate"],
  "prepare-publication" => %w[validate artifacts signer-image]
}.each do |name, dependencies|
  job = release.fetch(name)
  require_gate(Array(job["needs"]).sort == dependencies.sort, "#{name} dependencies")
  require_gate(!job.key?("continue-on-error"), "#{name} must succeed")
end

policy = release.fetch("validate").fetch("steps").select { |s| s["id"] == "release_policy" }
require_gate(policy.size == 1 && !policy.first.key?("if") && !policy.first.key?("continue-on-error"),
             "policy is mandatory")
require_gate(policy.first.fetch("run").start_with?("set -euo pipefail\npython3 -I -B scripts/release_manifest.py workflow-policy "),
             "reject publisher signing before building")

image = release.fetch("signer-image")
require_gate(image["if"] == "#{tag} || github.event_name == 'workflow_dispatch'", "image on tags and manual runs")
build = required_step(image, "platform/signer-image/check-reproducible.sh")
boot = required_step(image, "python3 -I -B platform/signer-image/run.py")
require_gate(build < boot, "rebuild before boot")
required_step(release.fetch("reproducible"),
              "SKIP_HOST_BUILD=1 ARTIFACTS=/tmp/repro signing-core/scripts/reproducible-cross-check.sh")

uploads = release.select do |_, job|
  job.fetch("steps").any? { |s| s.dig("with", "name") == "publication-candidate" }
end
require_gate(uploads.keys == ["prepare-publication"] && uploads.values.first["if"] == tag,
             "only a checked tag can stage publication")
publish = jobs("publish-release").fetch("publish")
require_gate(publish.fetch("if").strip == "github.event.workflow_run.conclusion == 'success' && " \
             "github.event.workflow_run.event == 'push'", "publisher requires a successful push")
puts "Release policy, rebuild, boot and publication dependencies verified"
