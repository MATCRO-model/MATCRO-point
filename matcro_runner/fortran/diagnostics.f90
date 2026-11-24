! Read-only diagnostic recorder for matcro_runner (no MATCRO code).
! Ported from the python_driver recorder; hooks are inserted by generate.instrument().
! Python-only recorder. All crop/soil arguments are INTENT(IN).
! Buffers and seasonal carries belong to Python; each process calls points serially.
module mod_driver_diagnostics
  use iso_c_binding
  use, intrinsic :: ieee_arithmetic
  implicit none
  logical :: diag_enabled=.false., normalized=.false., harvest_pending=.false.
  integer, parameter :: npcol=57, necol=47, maxperiod=400, maxevent=32
  real(c_double), pointer :: periods(:,:,:)=>null(), events(:,:,:)=>null(), carry(:,:)=>null()
  real(c_double), pointer :: daily(:,:,:)=>null()
  integer(c_int), pointer :: nperiod(:)=>null(), nevent(:)=>null()
  integer :: point=0, interval=5, capacity=400, clock_doy=0, step_seconds=3600, season_id=0
  integer :: old_plt=0, old_emr=0, old_flw=0, steps=0, active_steps=0, norm_steps=0
  real(8) :: clock_hour=0, old_dvs=0, start_day=1, start_hour=0
  real(8) :: snapshot(21), totals(10), shares(7), share_sums(7), season(6)
  real(8) :: soil_before(6), water_sum, water_min, lai_max, agb_max, temp_min, temp_max, air_temp
contains
  subroutine driver_diag_daily_begin(n,buffer) bind(C)
    !DEC$ ATTRIBUTES DLLEXPORT :: driver_diag_daily_begin
    integer(c_int),value :: n
    real(c_double),target,intent(inout) :: buffer(n,365,6)
    daily=>buffer; buffer=0d0
  end subroutine

  subroutine diag_thermal(dvr,vf,agdh,dvs)
    real(8),intent(in) :: dvr,vf,agdh,dvs
    daily(point,clock_doy,1)=dvs
    daily(point,clock_doy,2)=daily(point,clock_doy,2)+dvr*vf*step_seconds/86400d0
    daily(point,clock_doy,3:5)=[agdh/24d0,agdh,dble(season_id)]
    daily(point,clock_doy,6)=daily(point,clock_doy,6)+1d0
  end subroutine
  subroutine driver_diag_begin(n,spacing,record_capacity,pbuf,ebuf,pc,ec,season_carry) bind(C)
    !DEC$ ATTRIBUTES DLLEXPORT :: driver_diag_begin
    integer(c_int),value :: n,spacing,record_capacity
    real(c_double),target,intent(inout) :: pbuf(n,record_capacity,npcol),ebuf(n,maxevent,necol),season_carry(n,6)
    integer(c_int),target,intent(inout) :: pc(n),ec(n)
    periods=>pbuf; events=>ebuf; nperiod=>pc; nevent=>ec; carry=>season_carry
    interval=spacing; capacity=record_capacity; pc=0; ec=0; diag_enabled=.true.
  end subroutine

  subroutine driver_diag_end() bind(C)
    !DEC$ ATTRIBUTES DLLEXPORT :: driver_diag_end
    diag_enabled=.false.
    nullify(periods,events,nperiod,nevent,carry,daily)
  end subroutine

  subroutine reset_window()
    steps=0; active_steps=0; norm_steps=0; totals=0; share_sums=0
    water_sum=0; water_min=huge(1d0); lai_max=0; agb_max=0
    temp_min=huge(1d0); temp_max=-huge(1d0)
  end subroutine

  subroutine diag_point(p)
    integer,intent(in) :: p
    point=p; season=carry(p,:); start_day=1; start_hour=0; clock_doy=0
    snapshot=0; shares=ieee_value(0d0,ieee_quiet_nan); soil_before=0
    harvest_pending=.false.; normalized=.false.
    call reset_window()
  end subroutine

  subroutine diag_clock(doy,hour,tres,wstrs,wsl,tmp)
    integer,intent(in) :: doy,tres
    real(8),intent(in) :: hour,wstrs,wsl(5),tmp
    clock_doy=doy; clock_hour=hour; step_seconds=tres
    soil_before=[wstrs,wsl]; air_temp=tmp-273.15d0
    shares=ieee_value(0d0,ieee_quiet_nan); normalized=.false.
  end subroutine

  subroutine diag_before_crop(plt,emr,flw,dvs,yldn)
    integer,intent(in) :: plt,emr,flw,yldn
    real(8),intent(in) :: dvs
    old_plt=plt; old_emr=emr; old_flw=flw; old_dvs=dvs; season_id=yldn
  end subroutine

  subroutine diag_raw_partition(l,p)
    real(8),intent(in) :: l,p
    shares(1:2)=[l,p]; normalized=l+p>1d0
  end subroutine

  subroutine diag_planting(plt)
    integer,intent(in) :: plt
    if(old_plt==0 .and. plt>0) then
      ! Start exactly at this planting step; discard all off-season time.
      call reset_window()
      start_day=clock_doy; start_hour=clock_hour-step_seconds/7200d0
    endif
  end subroutine

  subroutine diag_actual_partition(l,p,s)
    real(8),intent(in) :: l,p,s
    shares(3:7)=[l,p,s,1d0-l-p,1d0-s]
  end subroutine

  subroutine diag_growth(s,gpp,rsp,tres,glf,gst,gsr,gso,grt,llf,lstr)
    real(8),intent(in) :: s(21),gpp,rsp,glf,gst,gsr,gso,grt,llf,lstr
    integer,intent(in) :: tres
    real(8) :: add(10)
    add=[gpp*tres,rsp*tres,s(2)*tres/86400d0,glf,gst,gsr,gso,grt,llf,lstr]
    totals=totals+add; active_steps=active_steps+1; share_sums=share_sums+shares
    season(1:3)=season(1:3)+add(1:3)
    season(4)=max(season(4),s(2)); season(5)=max(season(5),s(3))
    if(normalized) then
      norm_steps=norm_steps+1; season(6)=season(6)+1
    endif
  end subroutine

  subroutine write_event(kind)
    integer,intent(in) :: kind
    integer :: k
    if(nevent(point)<0) return
    if(nevent(point)>=maxevent) then
      nevent(point)=-1; return
    endif
    k=nevent(point)+1; nevent(point)=k
    events(point,k,1:4)=[dble(kind),dble(clock_doy),clock_hour,dble(season_id)]
    events(point,k,5:25)=snapshot
    events(point,k,29:34)=season
    events(point,k,35:41)=shares
    events(point,k,42:47)=soil_before
  end subroutine

  subroutine diag_crop_state(s,yldn,hdvs,lx1,lx2,px1,px2,dx1)
    real(8),intent(in) :: s(21),hdvs,lx1,lx2,px1,px2,dx1
    integer,intent(in) :: yldn
    snapshot=s; season_id=yldn
    if(old_plt==0 .and. s(19)>0) then
      season=0
      call write_event(1)
    endif
    if(old_flw==0 .and. s(21)>0) call write_event(3)
    if(old_dvs<lx2 .and. s(1)>=lx2) call write_event(4)
    if(old_dvs<px1 .and. s(1)>=px1) call write_event(5)
    if(old_dvs<px2 .and. s(1)>=px2) call write_event(6)
    if(old_dvs<dx1 .and. s(1)>=dx1) call write_event(7)
    if(old_dvs<lx1 .and. s(1)>=lx1) call write_event(8)
  end subroutine

  subroutine diag_emergence(s,yldn)
    real(8),intent(in) :: s(21)
    integer,intent(in) :: yldn
    if(old_emr==0 .and. s(20)>0) then
      snapshot=s; season_id=yldn
      call write_event(2)
    endif
  end subroutine

  subroutine diag_harvest(yld,sic,sih)
    real(8),intent(in) :: yld,sic,sih
    call write_event(9)
    if(nevent(point)>0) events(point,nevent(point),26:28)=[yld,sic,sih]
    harvest_pending=.true.
  end subroutine

  subroutine flush_period(wsl)
    real(8),intent(in) :: wsl(5)
    integer :: k
    real(8) :: end_hour
    if(steps==0) return
    if(nperiod(point)<0) return
    if(nperiod(point)>=capacity) then
      nperiod(point)=-1; return
    endif
    k=nperiod(point)+1; nperiod(point)=k
    end_hour=clock_hour+step_seconds/7200d0
    periods(point,k,1:7)=[start_day,start_hour,dble(clock_doy),end_hour, &
      dble(steps)*step_seconds/86400d0,dble(season_id),dble(active_steps)]
    periods(point,k,8:28)=snapshot
    periods(point,k,29:38)=totals
    if(active_steps>0) periods(point,k,39:45)=share_sums/dble(active_steps)
    periods(point,k,46:48)=[dble(norm_steps),water_sum/dble(steps),water_min]
    periods(point,k,49:53)=wsl
    periods(point,k,54:57)=[lai_max,agb_max,temp_min,temp_max]
    start_day=clock_doy; start_hour=end_hour
    if(end_hour>=24d0) then
      start_day=clock_doy+1; start_hour=0
    endif
    call reset_window()
  end subroutine

  subroutine diag_tick(s,yldn,wstrs,wsl)
    real(8),intent(in) :: s(21),wstrs,wsl(5)
    integer,intent(in) :: yldn
    ! Harvest resets PLT, so retain its final step through harvest_pending.
    ! An inherited PLT also retains the January part of a cross-year crop.
    if(old_plt==0 .and. s(19)==0d0 .and. .not.harvest_pending) return
    if(daily(point,clock_doy,6)==0d0) then
      daily(point,clock_doy,1)=s(1)
      daily(point,clock_doy,3:4)=[s(17)/24d0,s(17)]
    endif
    if(.not.harvest_pending) then
      snapshot=s; season_id=yldn
    endif
    steps=steps+1; water_sum=water_sum+wstrs; water_min=min(water_min,wstrs)
    lai_max=max(lai_max,snapshot(2)); agb_max=max(agb_max,snapshot(3))
    temp_min=min(temp_min,air_temp); temp_max=max(temp_max,air_temp)
    if(harvest_pending .or. (mod(clock_doy,interval)==0 .and. clock_hour>=24d0-step_seconds/7200d0)) then
      call flush_period(wsl)
    endif
    soil_before=[wstrs,wsl]
    harvest_pending=.false.
  end subroutine

  subroutine diag_end_point()
    call flush_period(soil_before(2:6))
    carry(point,:)=season
  end subroutine
end module mod_driver_diagnostics
