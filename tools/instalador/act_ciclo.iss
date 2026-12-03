// ACT (2-dic, pedido de Cristian Cubides): el Setup se niega a instalar
// mientras el equipo tiene un ciclo en curso. Lo incluye autoclave.iss dentro
// de [Code]; tests/test_act_setup_ciclo.py lo compila en un Setup mínimo y lo
// ejecuta contra un backend falso (la URL se cambia con UrlEstadoAutoclave).
//
// Consulta GET /status del backend local (Autoclave abierto en esta sesión):
//   - sin respuesta (Autoclave cerrado): se instala;
//   - 503 de arranque (arranque_en_curso / arranque_fallido): sin control no
//     hay ciclo: se instala;
//   - 200 con machine_state = CICLO (también esperando la entrega de la
//     cámara o la confirmación del resultado): NO se instala;
//   - cualquier otra respuesta (otro código, sin machine_state): no se puede
//     verificar: NO se instala (falla cerrada).
// La otra mitad la hace el backend: con un proceso Autoclave_Setup_* en
// marcha, POST /cycle/start responde 409 `actualizacion_pendiente`.

#ifndef UrlEstadoAutoclave
  #define UrlEstadoAutoclave "http://127.0.0.1:8000/status"
#endif

function ConsultarEstadoAutoclave(var Respuesta: String): Integer;
var
  Http: Variant;
begin
  Result := -1;
  Respuesta := '';
  try
    Http := CreateOleObject('WinHttp.WinHttpRequest.5.1');
    // directo, sin el proxy que pudiera tener configurado WinHTTP
    Http.SetProxy(1);
    Http.SetTimeouts(2000, 2000, 3000, 5000);
    Http.Open('GET', '{#UrlEstadoAutoclave}', False);
    Http.Send('');
    Result := Http.Status;
    Respuesta := Http.ResponseText;
  except
    Result := -1;
  end;
end;

// '' si se puede instalar; si no, el mensaje para el usuario
function MotivoCicloEnCurso: String;
var
  Codigo: Integer;
  Respuesta: String;
begin
  Result := '';
  Codigo := ConsultarEstadoAutoclave(Respuesta);
  if Codigo = -1 then
  begin
    Log('ACT: Autoclave no responde en {#UrlEstadoAutoclave}: no hay ciclo que proteger');
    exit;
  end;
  StringChangeEx(Respuesta, ' ', '', True);
  StringChangeEx(Respuesta, #9, '', True);
  StringChangeEx(Respuesta, #13, '', True);
  StringChangeEx(Respuesta, #10, '', True);
  if (Codigo = 503) and (Pos('"codigo":"arranque_', Respuesta) > 0) then
  begin
    Log('ACT: Autoclave en arranque (sin control): se puede instalar');
    exit;
  end;
  if Codigo <> 200 then
    Result := CustomMessage('CicloNoVerificable')
  else if Pos('"machine_state":"CICLO"', Respuesta) > 0 then
    Result := CustomMessage('CicloEnCurso')
  else if Pos('"machine_state":"', Respuesta) = 0 then
    Result := CustomMessage('CicloNoVerificable');
  if Result <> '' then
    Log('ACT: no se instala (HTTP ' + IntToStr(Codigo) + '): ' + Result)
  else
    Log('ACT: Autoclave abierto sin ciclo en curso: se puede instalar');
end;
