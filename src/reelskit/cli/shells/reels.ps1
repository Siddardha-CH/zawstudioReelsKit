# Completion of the reels command for PowerShell. Two lines set it up:
#   reels completion powershell > "$HOME/reels-completion.ps1"
#   New-Item (Split-Path $PROFILE) -ItemType Directory -Force; Add-Content $PROFILE '. "$HOME/reels-completion.ps1"'
# Repeat the first line after an update of the kit.

$global:ReelsCompletion = @{}
@(
@TABLE@
) | ForEach-Object {
    $place, $value, $help = $_ -split '\|', 3
    if (-not $global:ReelsCompletion.ContainsKey($place)) { $global:ReelsCompletion[$place] = [ordered]@{} }
    $global:ReelsCompletion[$place][$value] = $help
}

Register-ArgumentCompleter -Native -CommandName reels, reels.exe -ScriptBlock {
    param($current, $command, $cursor)
    $known = $global:ReelsCompletion
    $place, $option, $position = 'reels', '', 1
    foreach ($element in $command.CommandElements | Select-Object -Skip 1) {
        if ($element.Extent.EndOffset -ge $cursor) { break }
        $word = $element.Extent.Text
        if ($option) {
            $many = $known["$place $option"].Contains('<many>')
            if ($many -and $word -notlike '-*') { continue }
            $option = ''
            if (-not $many) { continue }
        }
        if ($word -like '-*') {
            if ($known.ContainsKey("$place $word")) { $option = $word }
        } elseif ($known[$place].Contains($word)) {
            $place = "$place $word"
        } else {
            $position += 1
        }
    }
    $places = @(if ($option) { "$place $option" } else { $place, "$place $position" })
    $found = foreach ($name in $places) {
        if ($known.ContainsKey($name)) { $known[$name].GetEnumerator() }
    }
    if ("$current" -like '-*') { $found = $known[$place].GetEnumerator() | Where-Object Key -Like '-*' }
    elseif ("$current" -or $option -or ($found | Where-Object Key -NotMatch '^(-|<text>)')) {
        $found = $found | Where-Object Key -NotLike '-*'
    }
    $start = [WildcardPattern]::Escape("$current")
    foreach ($entry in $found) {
        if ($entry.Key -eq '<project>') {
            $typed = [WildcardPattern]::Escape("$current".Replace('\', '/').Trim("'", '"'))
            Get-ChildItem work/projects -Directory -ErrorAction SilentlyContinue | ForEach-Object {
                if ($_.Name -like "$typed*" -or "work/projects/$($_.Name)" -like "$typed*") {
                    $path = Join-Path (Join-Path work projects) $_.Name
                    if ($path -match '[^\w.\\/-]') { $path = "'" + $path.Replace("'", "''") + "'" }
                    [Management.Automation.CompletionResult]::new($path, $_.Name, 'ProviderContainer', $path)
                }
            }
        } elseif ($entry.Key -notlike '<*' -and $entry.Key -like "$start*") {
            $help = if ($entry.Value) { $entry.Value } else { $entry.Key }
            $kind = if ($entry.Key -like '-*') { 'ParameterName' } else { 'ParameterValue' }
            [Management.Automation.CompletionResult]::new($entry.Key, $entry.Key, $kind, $help)
        }
    }
}
