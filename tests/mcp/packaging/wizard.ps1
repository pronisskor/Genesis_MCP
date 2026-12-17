param(
    [Parameter(Mandatory=$true)][string]$Setup,
    [Parameter(Mandatory=$true)][string]$Folder
)

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms
$script:destination = [IO.Path]::GetFullPath($Folder)
$script:visited = $false
$script:controlError = $null
$assembly = [Reflection.Assembly]::LoadFrom([IO.Path]::GetFullPath($Setup))
$chooseFolder = $assembly.GetType('GenesisMcpSetup').GetMethod('ChooseInstallPath', [Reflection.BindingFlags]'NonPublic,Static')
$timer = New-Object System.Windows.Forms.Timer
$timer.Interval = 100
$timer.add_Tick({
    if ([System.Windows.Forms.Application]::OpenForms.Count -eq 0) { return }
    $timer.Stop()
    $form = [System.Windows.Forms.Application]::OpenForms[0]
    $form.Location = New-Object Drawing.Point(-32000, -32000)
    try {
        $field = $form.Controls | Where-Object { $_ -is [System.Windows.Forms.TextBox] } | Select-Object -First 1
        if (!$field -or $field.Visible) { throw 'Folder field must start hidden' }
        $form.AcceptButton.PerformClick()
        if (!$field.Visible) { throw 'Next did not open the folder picker' }
        $script:visited = $true
        $field.Text = $script:destination
        $form.AcceptButton.PerformClick()
    } catch {
        $script:controlError = $_.Exception.Message
        $form.Close()
    }
})

$timer.Start()
try { $chosen = $chooseFolder.Invoke($null, @($script:destination + '-default')) }
finally { $timer.Dispose() }
if ($script:controlError) { throw $script:controlError }
if (!$script:visited -or $chosen -ne $script:destination) { throw 'Wizard did not return the selected folder' }
[pscustomobject]@{ next_opens_folder_selection = $true; chosen_folder_verified = $true; path = $chosen } | ConvertTo-Json
