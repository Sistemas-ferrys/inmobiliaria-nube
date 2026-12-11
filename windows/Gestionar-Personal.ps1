param([ValidateSet('Arrancar','Parar','Comprobar','CrearUsuario','RevocarUsuario','VincularEmpleado')][string]$Accion='Comprobar',[int]$Empresa,[string]$Usuario,[string]$Nombre,[ValidateSet('employee','manager','hr','technician','accountant')][string]$Rol='employee',[string]$Responsable,[int]$EmpleadoOdoo,[switch]$IntegracionOdoo)
. "$PSScriptRoot\Local-Comun.ps1"
Assert-Docker
$path = Join-Path $script:ProjectRoot '.env.employee'
if (-not (Test-Path -LiteralPath $path)) { throw 'Ejecuta Preparar-Personal.ps1.' }
Push-Location $script:ProjectRoot
try {
    $compose = @('compose','--project-name','patrimonio-personal','--env-file','.env.employee','-f','compose.employee.yaml')
    if ($IntegracionOdoo) {
        if (-not (Test-Path -LiteralPath (Join-Path $script:ProjectRoot '.env.employee.integration'))) { throw 'Falta configuracion privada de integracion HR. Consulta GUIA_TECNICA_20261117.md.' }
        $compose += @('-f','compose.employee.odoo.yaml','--profile','odoo')
    }
    & docker.exe @compose config --quiet
    if ($LASTEXITCODE -ne 0) { throw 'Configuracion Personal no valida.' }
    switch ($Accion) {
        'Arrancar' { & docker.exe @compose up -d --build }
        'Parar' { & docker.exe @compose stop }
        'Comprobar' { & docker.exe @compose ps; & docker.exe @compose exec -T employee python -m employee.cli check }
        'CrearUsuario' {
            if (-not $Empresa -or -not $Usuario -or -not $Nombre) { throw 'Indica Empresa, Usuario, Nombre y Rol.' }
            $arguments = @('exec','employee','python','-m','employee.cli','add-user','--company',[string]$Empresa,'--username',$Usuario,'--name',$Nombre,'--role',$Rol)
            if ($Responsable) { $arguments += @('--manager',$Responsable) }
            if ($EmpleadoOdoo) { $arguments += @('--odoo-id',[string]$EmpleadoOdoo) }
            & docker.exe @compose @arguments
        }
        'RevocarUsuario' {
            if (-not $Usuario) { throw 'Indica Usuario.' }
            & docker.exe @compose exec -T employee python -m employee.cli revoke --username $Usuario
        }
        'VincularEmpleado' {
            if (-not $Usuario -or -not $EmpleadoOdoo) { throw 'Indica Usuario y EmpleadoOdoo existente; no se crea un empleado en Odoo.' }
            & docker.exe @compose exec -T employee python -m employee.cli link-employee --username $Usuario --odoo-id $EmpleadoOdoo
        }
    }
    if ($LASTEXITCODE -ne 0) { throw 'Operacion no completada; revisar salida anterior.' }
} finally { Pop-Location }
